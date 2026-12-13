"""Policy-gated leagues, local production weeks and verified synthetic roster setup."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction
from hashlib import sha256
from typing import NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from focus.codec import content_sha256
from focus.gridiron.cards import _league_gate, player_card_gate
from focus.gridiron.contracts import (
    Enrollment,
    Franchise,
    GateContext,
    League,
    LeagueMode,
    Phase,
    Player,
    PlayerKind,
    RosterEntry,
    Season,
    WeekWindow,
)
from focus.gridiron.identity import call_sign, gridiron_id, identity_token, validate_identity_policy
from focus.gridiron.policy import GridironPolicy, gridiron_policy_errors
from focus.gridiron.roster import (
    Membership,
    active_in,
    avatar_squad,
    effective_decision,
    formation_slots,
    validate_entry,
)
from focus.performance import score as canonical


@dataclass(frozen=True, slots=True)
class Setup:
    league: League
    season: Season
    franchises: tuple[Franchise, ...]
    weeks: tuple[WeekWindow, ...]
    players: tuple[Player, ...]
    enrollments: tuple[Enrollment, ...]
    roster: tuple[RosterEntry, ...]


def _require(ok, reason="INVALID_GRIDIRON_SETUP"):
    if not ok:
        raise ValueError(reason)


def _text(value, limit, *, code=False):
    _require(
        type(value) is str
        and value
        and value.isprintable()
        and value.strip() == value
        and len(value.encode("utf-16-le")) <= 2 * limit
    )
    if code:
        _require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", value))
    return value


def _zone(tz):
    try:
        return tz if isinstance(tz, ZoneInfo) else ZoneInfo(tz)
    except (ValueError, TypeError, ZoneInfoNotFoundError):
        raise ValueError("INVALID_GRIDIRON_TIMEZONE") from None


def _iso_week(monday):
    year, week, _ = monday.isocalendar()
    _require(1000 <= year <= 2999, "INVALID_GRIDIRON_WEEK")
    return f"{year:04d}-W{week:02d}"


def week_windows(season: Season, tz: str | ZoneInfo) -> list[WeekWindow]:
    """Compute each Monday in civil time. Apply evidence lag in elapsed UTC hours."""
    _require(
        type(season.regular_weeks) is int
        and 1 <= season.regular_weeks <= 52
        and type(season.playoff_franchises) is int
        and season.playoff_franchises in (0, 2, 4)
        and type(season.franchise_count) is int
        and 2 <= season.franchise_count <= 32767
        and season.playoff_franchises <= season.franchise_count
        and type(season.lag_hours) is int
        and season.lag_hours > 8,
        "INVALID_GRIDIRON_SEASON",
    )
    zone = _zone(tz)
    try:
        monday = date.fromisoformat(season.start_iso_week + "-1")
    except (TypeError, ValueError):
        raise ValueError("INVALID_GRIDIRON_WEEK") from None
    _require(_iso_week(monday) == season.start_iso_week, "INVALID_GRIDIRON_WEEK")
    phases = [Phase.REGULAR] * season.regular_weeks
    if season.playoff_franchises == 4:
        phases.append(Phase.SEMIFINAL)
    if season.playoff_franchises:
        phases.append(Phase.FINAL)
    weeks = []
    for number, phase in enumerate(phases, 1):
        start = datetime.combine(monday, time.min, zone).astimezone(UTC)
        label = _iso_week(monday)
        monday += timedelta(weeks=1)
        end = datetime.combine(monday, time.min, zone).astimezone(UTC)
        try:
            cutoff = end + timedelta(hours=season.lag_hours)
        except OverflowError:
            raise ValueError("INVALID_GRIDIRON_WEEK") from None
        weeks.append(
            WeekWindow(
                gridiron_id("GWK", season.id, number),
                season.id,
                number,
                phase,
                label,
                start,
                end,
                cutoff,
            )
        )
    return weeks


def is_due(week, as_of, watermark, previous_closed, policy, *, live=False):
    if as_of.utcoffset() is None or as_of < week.cutoff_utc:
        return "CUTOFF_NOT_REACHED"
    if watermark is None or watermark.utcoffset() is None or watermark < week.cutoff_utc:
        return "EVALUATE_PENDING"
    if week.number > 1 and previous_closed is not True:
        return "PREVIOUS_WEEK_OPEN"
    if live and not policy.live_confirmed:
        return "GRIDIRON_LIVE_NOT_CONFIRMED"
    if gridiron_policy_errors(policy):
        return "GRIDIRON_POLICY_INVALID"
    lag = week.cutoff_utc - week.end_utc
    if lag.microseconds or lag.days * 86400 + lag.seconds != policy.week_evidence_lag_hours * 3600:
        return "GRIDIRON_POLICY_INVALID"
    return None


def jersey_ink(color_hex: str) -> str:
    """WCAG relative luminance, choosing the higher-contrast endpoint."""
    _require(
        isinstance(color_hex, str) and re.fullmatch("#[0-9A-F]{6}", color_hex), "INVALID_GRIDIRON_COLOR"
    )
    with localcontext() as ctx:
        ctx.prec = 40

        def linear(i):
            c = Decimal(int(color_hex[i : i + 2], 16)) / 255
            if c <= Decimal("0.04045"):
                return c / Decimal("12.92")
            return ((c + Decimal("0.055")) / Decimal("1.055")) ** Decimal("2.4")

        luminance = sum(
            linear(i) * Decimal(weight) for i, weight in ((1, "0.2126"), (3, "0.7152"), (5, "0.0722"))
        )
        padded = luminance + Decimal("0.05")
        return "#000000" if padded * padded >= Decimal("0.0525") else "#FFFFFF"


def create_league(repo, spec, mode, settings, *, policy=None) -> League:
    """Validate before any repository write. The full setup is committed as one unit."""
    mode = LeagueMode(mode)
    _require(
        spec["mode"] == mode
        and (
            (settings.mode == "fixture" and mode is LeagueMode.FIXTURE)
            or (settings.mode == "live" and mode is not LeagueMode.FIXTURE)
        ),
        "GRIDIRON_MODE_MISMATCH",
    )
    scope = _text(spec["scope_key"], 128)
    _require(scope == settings.scope_key, "SCOPE_MISMATCH")
    code = _text(spec["league_code"], 40, code=True)
    zone = _text(spec["site_timezone"], 64)
    _zone(zone)
    league = League(gridiron_id("GLG", scope, code), scope, code, _text(spec["title"], 100), mode, zone)
    if policy is None:
        policy = getattr(repo, "gridiron_policy", None)
    if not policy:
        raise ValueError("GRIDIRON_POLICY_INVALID")
    context = GateContext(league, policy, settings)
    if mode is LeagueMode.LIVE_PERSONAL and player_card_gate(context):
        raise ValueError("PLAYER_CARDS_DISABLED")
    if reason := _league_gate(context):
        raise ValueError(reason)
    _require(not gridiron_policy_errors(policy), "GRIDIRON_POLICY_INVALID")
    validate_identity_policy(policy)
    return league


def create_season(league: League, spec, policy: GridironPolicy) -> Season:
    _require(
        policy.policy_id is not None and policy.week_basis == "ISO_WEEK_OF_SHIFT_START_DATE",
        "GRIDIRON_POLICY_INVALID",
    )
    count = len(spec["franchises"])
    code = _text(spec["season_code"], 40, code=True)
    regular = policy.season_regular_weeks
    playoffs = min(policy.season_playoff_franchises, 2 if count < 4 else 4)
    _require(
        type(spec["regular_weeks"]) is int
        and spec["regular_weeks"] == regular
        and type(spec["playoff_franchises"]) is int
        and spec["playoff_franchises"] in {policy.season_playoff_franchises, playoffs},
        "GRIDIRON_POLICY_MISMATCH",
    )
    season = Season(
        gridiron_id("GSN", league.id, code),
        league.id,
        code,
        spec["start_iso_week"],
        regular,
        playoffs,
        count,
        policy.policy_id,
        policy.week_evidence_lag_hours,
    )
    week_windows(season, league.timezone)
    return season


def _franchise(league, row):
    code = _text(row["code"], 40, code=True)
    short = _text(row["short_name"], 8, code=True)
    _require(short.isalnum())
    color = row["color_hex"]
    return Franchise(
        gridiron_id("GFR", league.id, code),
        league.id,
        code,
        _text(row["focus_team"], 80),
        _text(row["display_name"], 100),
        short,
        color,
        jersey_ink(color),
    )


def _entry(season, player, franchise, first, last, membership, decision, existing):
    row = RosterEntry(
        gridiron_id("GRS", season.id, franchise.id, player.id, first),
        season.id,
        franchise.id,
        player.id,
        player.position,
        first,
        last,
        membership.receipt_sha if membership else None,
    )
    if reason := validate_entry(row, player, franchise, membership, decision, existing):
        raise ValueError(reason)
    existing.append(row)


def _people(league, season, weeks, franchises, policy, people, identity_key, authorities, used):
    _require(isinstance(identity_key, bytes) and identity_key, "IDENTITY_KEY_REQUIRED")
    _require(authorities is not None, "TEAM_MEMBERSHIP_UNVERIFIED")
    by_code = {f.code: f for f in franchises}
    slots = formation_slots(policy)
    eligible = defaultdict(dict)
    decisions, players, intervals = [], [], []
    ordinals = sorted(people, key=lambda person: (person["franchise"], person["number"]))
    _require(len({person["code"] for person in ordinals}) == len(ordinals))
    _require(len({(p["franchise"], p["number"]) for p in ordinals}) == len(ordinals))
    tokens = set()
    # Reserve a jersey at both ends of any declared transfer. An identity gets
    # one number for the entire season, including when switching franchises.
    for ordinal, person in enumerate(ordinals):
        _require(set(person) == {"code", "person_id", "number", "franchise", "decisions", "transfer"})
        _require(type(person["number"]) is int and 1 <= person["number"] <= 99)
        _require(re.fullmatch("PER-[0-9a-f]{64}", person["person_id"]))
        token = identity_token(identity_key, league.scope, person["person_id"])
        _require(token not in tokens)
        tokens.add(token)
        src, transfer = person["franchise"], person["transfer"]
        _require(src in by_code)
        dst = src
        if transfer is not None:
            _require(
                set(transfer) == {"week", "franchise"}
                and type(transfer["week"]) is int
                and 1 < transfer["week"] <= len(weeks)
            )
            dst = transfer["franchise"]
            _require(dst in by_code and dst != src, "GRIDIRON_ROSTER_SCOPE")
        jersey = next((n for n in range(1, 100) if n not in used[src] and n not in used[dst]), None)
        _require(jersey is not None, "GRIDIRON_JERSEY_CAPACITY")
        used[src].add(jersey)
        used[dst].add(jersey)
        kind = PlayerKind.SYNTHETIC_PERSON
        player = Player(
            gridiron_id("GPL", league.id, kind, token.hex()),
            league.id,
            kind,
            call_sign(league.id, ordinal),
            jersey,
            slots[(person["number"] - 1) % len(slots)][1],
            token,
        )
        players.append(player)
        current = []
        changed = set()
        for row in person["decisions"]:
            number = row["week"]
            _require(
                set(row) == {"week", "decision"}
                and type(number) is int
                and 1 <= number <= len(weeks)
                and number not in changed
                and row["decision"] in {"OPT_IN", "OPT_OUT"},
                "INVALID_ENROLLMENT",
            )
            changed.add(number)
            at = weeks[number - 1].start_utc
            decision = Enrollment(
                gridiron_id("GEN", player.id, season.id, at.isoformat()),
                season.id,
                player.id,
                row["decision"],
                at,
                at,
            )
            decisions.append(decision)
            current.append(decision)
        active = first = None
        for week in weeks:
            decision = effective_decision(current, week.start_utc)
            team = dst if transfer and week.number >= transfer["week"] else src
            selected = team if decision == "OPT_IN" else None
            if selected == active:
                continue
            if active is not None:
                intervals.append((player, by_code[active], first, week.number - 1))
            if selected is not None:
                first = week.number
                eligible[first][token] = player.id
            active = selected
        if active is not None:
            intervals.append((player, by_code[active], first, None))

    # Only eligible tokens may acquire a proof. No person transport ID leaves
    # the scope of this function or appears on a league row.
    proofs = {}
    for number, opted_in in eligible.items():
        for row in authorities.team_authority(league.scope, number):
            token = identity_token(identity_key, league.scope, row.person_id)
            if token not in opted_in:
                continue
            key = number, opted_in[token]
            _require(key not in proofs and row.scope_key == league.scope, "TEAM_MEMBERSHIP_UNVERIFIED")
            proofs[key] = Membership(row.snapshot_id, token, row.effective_team, row.effective_basis)
    roster = []
    for player, franchise, first, last in intervals:
        _entry(season, player, franchise, first, last, proofs.get((first, player.id)), "OPT_IN", roster)
    decisions.sort(key=lambda item: (item.player_id, item.decided_at))
    return players, decisions, roster


def build_setup(spec, settings, policy, *, identity_key=None, authorities=None) -> Setup:
    """Prepare one complete immutable setup with no partial writes or live credentials."""
    try:
        league = create_league(None, spec, spec["mode"], settings, policy=policy)
        season = create_season(league, spec, policy)
        weeks = tuple(week_windows(season, league.timezone))
        franchises = tuple(
            sorted((_franchise(league, row) for row in spec["franchises"]), key=lambda f: f.code)
        )
        for attr in ("code", "focus_team", "short_name"):
            _require(
                len({getattr(f, attr).casefold() for f in franchises}) == len(franchises),
                "GRIDIRON_FRANCHISE_CONFLICT",
            )
        players, enrollments, roster = [], [], []
        used = defaultdict(set)
        for franchise in franchises:
            for avatar in avatar_squad(franchise, policy):
                players.append(avatar)
                used[franchise.code].add(avatar.number)
                _entry(season, avatar, franchise, 1, None, None, None, roster)
        if spec.get("people"):
            _require(league.mode is LeagueMode.FIXTURE, "PLAYER_CARDS_DISABLED")
            if reason := player_card_gate(GateContext(league, policy, settings)):
                raise ValueError(reason)
            persons, enrollments, entries = _people(
                league,
                season,
                weeks,
                franchises,
                policy,
                spec["people"],
                identity_key,
                authorities,
                used,
            )
            players.extend(persons)
            roster.extend(entries)
        _require(len({p.alias.casefold() for p in players}) == len(players), "GRIDIRON_ALIAS_COLLISION")
        return Setup(
            league, season, franchises, weeks, tuple(players), tuple(enrollments), tuple(roster)
        )
    except (KeyError, IndexError, TypeError, AttributeError):
        raise ValueError("INVALID_GRIDIRON_SETUP") from None


class Pairing(NamedTuple):
    home: str
    away: str


@dataclass(frozen=True, slots=True)
class StandingRow:
    season_id: str
    through_week_number: int
    franchise_id: str
    played: int
    wins: int
    losses: int
    ties: int
    not_played: int
    points_for: int
    points_against: int
    league_points: int
    win_pct: Decimal | None
    standing_rank: int
    playoff_seed: int | None
    source_sha: str


@dataclass(frozen=True, slots=True)
class Award:
    id: str
    dedupe_key: str
    season_id: str
    week_id: str | None
    award_code: str
    subject_kind: str
    franchise_id: str | None
    player_id: str | None
    revision: int
    revoked: bool
    supersedes_award_id: str | None
    evidence_sha: str
    detail: str


def _entrants(franchises):
    """SeasonFranchise.EntryOrdinal is code order. Bare ids already carry ordinal order."""
    ordered = list(franchises)
    if all(isinstance(f, Franchise) for f in ordered):
        _require(len({f.code for f in ordered}) == len(ordered), "GRIDIRON_FRANCHISE_CONFLICT")
        ordered = [f.id for f in sorted(ordered, key=lambda f: f.code)]
    _require(
        len(ordered) >= 2
        and all(type(k) is str and k for k in ordered)
        and len(set(ordered)) == len(ordered),
        "GRIDIRON_FRANCHISE_CONFLICT",
    )
    return ordered


def _pairings(ordered, index):
    # Rotation fixes participant zero. Computing a single round does not
    # require building a quadratic season matrix for a short regular season.
    circle = ordered + ([None] if len(ordered) % 2 else [])
    period = len(circle) - 1
    cycle, turn = divmod(index, period)
    if turn:
        circle = [circle[0], *circle[-turn:], *circle[1:-turn]]
    result = []
    for i in range(len(circle) // 2):
        left, right = circle[i], circle[-1 - i]
        if left is not None and right is not None:
            result.append(Pairing(right, left) if (turn + i + cycle) % 2 else Pairing(left, right))
    return result


def round_robin(franchises, regular_weeks: int) -> list[list[Pairing]]:
    """Return dense slots, skipping each odd-sized round's bye before numbering."""
    _require(type(regular_weeks) is int and 1 <= regular_weeks <= 52, "INVALID_GRIDIRON_SEASON")
    ordered = _entrants(franchises)
    return [_pairings(ordered, index) for index in range(regular_weeks)]


def _fixture(week, slot, home, away, home_seed=None, away_seed=None):
    from focus.gridiron.game_contracts import FixtureSpec

    _require(
        week.id == gridiron_id("GWK", week.season_id, week.number)
        and 1 <= slot <= 255
        and home != away,
        "INVALID_GRIDIRON_FIXTURE",
    )
    return FixtureSpec(
        gridiron_id("GFX", week.season_id, week.number, slot),
        week.season_id,
        week.id,
        week.number,
        slot,
        week.phase,
        home,
        away,
        home_seed,
        away_seed,
    )


def _season_members(setup):
    members = {f.id: f.code for f in setup.franchises}
    _require(
        len(members) == len(setup.franchises) == setup.season.franchise_count
        and setup.league.id == setup.season.league_id
        and all(f.league_id == setup.league.id for f in setup.franchises),
        "GRIDIRON_FRANCHISE_MISMATCH",
    )
    return members


def create_fixtures(setup: Setup, week: WeekWindow):
    """Generate one regular week from the immutable setup, independent of result revisions."""
    _season_members(setup)
    _require(
        week.season_id == setup.season.id
        and week.phase == Phase.REGULAR
        and 1 <= week.number <= setup.season.regular_weeks
        and week == setup.weeks[week.number - 1],
        "INVALID_GRIDIRON_WEEK",
    )
    return [
        _fixture(week, slot, *pair)
        for slot, pair in enumerate(_pairings(_entrants(setup.franchises), week.number - 1), 1)
    ]


def _pct(wins, ties, played):
    if not played:
        return None
    return canonical.round_half_up(Fraction(2 * wins + ties, 2 * played), 3)


def validate_standings(rows, season_id, through_week):
    """Check projected arithmetic and rank continuity without depending on query order."""
    rows = tuple(rows)
    ok = "INVALID_GRIDIRON_STANDINGS"
    _require(
        type(through_week) is int
        and through_week >= 1
        and len(rows) >= 2
        and len({r.franchise_id for r in rows}) == len(rows)
        and len({r.source_sha for r in rows}) == 1
        and re.fullmatch("[a-f0-9]{64}", rows[0].source_sha),
        ok,
    )
    ordered = sorted(rows, key=lambda r: r.standing_rank)
    count = sum(r.playoff_seed is not None for r in rows)
    _require(count in (0, 2, 4), ok)
    for rank, r in enumerate(ordered, 1):
        _require(
            r.season_id == season_id
            and r.through_week_number == through_week
            and r.standing_rank == rank
            and r.playoff_seed == (rank if rank <= count else None)
            and all(
                type(n) is int and n >= 0
                for n in (
                    r.wins,
                    r.ties,
                    r.losses,
                    r.not_played,
                    r.played,
                    r.points_for,
                    r.points_against,
                    r.league_points,
                )
            )
            and r.played == r.wins + r.ties + r.losses
            and r.played + r.not_played <= through_week
            and r.league_points == 2 * r.wins + r.ties
            and r.win_pct == _pct(r.wins, r.ties, r.played),
            ok,
        )
    keys = [(-r.league_points, r.points_against - r.points_for, -r.points_for) for r in ordered]
    _require(
        keys == sorted(keys)
        and sum(r.wins - r.losses for r in rows) == 0
        and sum(r.points_for - r.points_against for r in rows) == 0
        and sum(r.ties for r in rows) % 2 == 0
        and sum(r.not_played for r in rows) % 2 == 0,
        ok,
    )
    return True


def _games(results, season_id, through):
    """Accept current heads or a revision history. Never combine foreign or forked results."""
    current = {}
    seen = {}
    for g in results:
        fx = g.spec
        _require(
            fx.season_id == season_id
            and fx.week_id == gridiron_id("GWK", season_id, fx.week_number)
            and fx.id == gridiron_id("GFX", season_id, fx.week_number, fx.slot)
            and fx.home_franchise_id != fx.away_franchise_id
            and fx.week_number > 0
            and type(g.revision) is int
            and g.revision >= 1
            and g.id == gridiron_id("GGR", fx.id, g.revision)
            and g.supersedes == (gridiron_id("GGR", fx.id, g.revision - 1) if g.revision > 1 else None),
            "INVALID_GRIDIRON_RESULT",
        )
        if fx.week_number > through:
            continue
        # Input ordering cannot hide a fork in a superseded revision.
        _require(seen.setdefault(g.id, g) == g, "GRIDIRON_REVISION_INVALID")
        prior = current.get(fx.id)
        if prior:
            _require(prior.spec == fx, "GRIDIRON_REVISION_INVALID")
            if prior.revision >= g.revision:
                continue
        current[fx.id] = g
    return sorted(current.values(), key=lambda g: (g.spec.week_number, g.spec.slot))


def _winner(game):
    """Do not award wins to unknown regular games or resolve a reviewed void here."""
    spec = game.spec
    home, away = spec.home_franchise_id, spec.away_franchise_id
    result = None
    if game.outcome == "SIMULATED":
        h, a = game.home_points, game.away_points
        _require(all(type(n) is int and n >= 0 for n in (h, a)), "INVALID_GRIDIRON_RESULT")
        if h != a:
            result = home if h > a else away
        elif spec.phase != Phase.REGULAR:
            _require(game.tiebreak_rule == "HIGHER_SEED", "INVALID_GRIDIRON_TIEBREAK")
            result = home
    else:
        _require(
            game.outcome in ("RATING_UNKNOWN", "VOIDED")
            and game.home_points is None
            and game.away_points is None,
            "INVALID_GRIDIRON_RESULT",
        )
        if game.outcome == "RATING_UNKNOWN" and spec.phase != Phase.REGULAR:
            _require(game.tiebreak_rule == "HIGHER_SEED_BY_VOID", "INVALID_GRIDIRON_TIEBREAK")
            result = home
    _require(result == game.winner_franchise_id, "INVALID_GRIDIRON_WINNER")
    return result


@dataclass(slots=True)
class _Record:
    wins: int = 0
    losses: int = 0
    ties: int = 0
    not_played: int = 0
    points_for: int = 0
    points_against: int = 0

    def add(self, own, other):
        if own is None:
            self.not_played += 1
            return
        self.points_for += own
        self.points_against += other
        self.wins += own > other
        self.losses += own < other
        self.ties += own == other

    @property
    def league_points(self):
        return 2 * self.wins + self.ties


def build_standings(
    results, setup: Setup, through_week: int, *, require_complete=True
) -> list[StandingRow]:
    """Rebuild from one current result per scheduled regular fixture. Byes have no result."""
    season = setup.season
    _require(
        type(through_week) is int and 1 <= through_week <= len(setup.weeks), "INVALID_GRIDIRON_WEEK"
    )
    members = _season_members(setup)
    counts = {fid: _Record() for fid in members}
    end = min(through_week, season.regular_weeks)
    pending = {f.id: f for week in setup.weeks[:end] for f in create_fixtures(setup, week)}
    sources = []
    for game in _games(results, season.id, end):
        fx = game.spec
        _require(fx == pending.pop(fx.id, None), "INVALID_GRIDIRON_FIXTURE")
        _winner(game)
        sources.append((game.id, game.revision))
        counts[fx.home_franchise_id].add(game.home_points, game.away_points)
        counts[fx.away_franchise_id].add(game.away_points, game.home_points)
    _require(not pending or not require_complete, "GRIDIRON_RESULTS_INCOMPLETE")
    digest = content_sha256(sorted(sources))

    def rank_key(fid):
        c = counts[fid]
        return -c.league_points, c.points_against - c.points_for, -c.points_for, members[fid]

    rows = []
    for rank, fid in enumerate(sorted(counts, key=rank_key), 1):
        c = counts[fid]
        played = c.wins + c.losses + c.ties
        rows.append(
            StandingRow(
                season.id,
                through_week,
                fid,
                played,
                c.wins,
                c.losses,
                c.ties,
                c.not_played,
                c.points_for,
                c.points_against,
                c.league_points,
                _pct(c.wins, c.ties, played),
                rank,
                rank if rank <= season.playoff_franchises else None,
                digest,
            )
        )
    validate_standings(rows, season.id, through_week)
    return rows


def playoff_fixtures(standings, week: WeekWindow, phase=None, *, semifinals=()):
    """Compute the expected next round. Callers compare existing immutable slots on revisions."""
    rows = tuple(standings)
    _require(
        week.phase in (Phase.SEMIFINAL, Phase.FINAL)
        and (phase is None or phase == week.phase)
        and rows,
        "INVALID_GRIDIRON_WEEK",
    )
    seed = {r.playoff_seed: r.franchise_id for r in rows if r.playoff_seed is not None}
    from_semis = week.phase == Phase.FINAL and len(seed) == 4
    through = rows[0].through_week_number
    _require(
        through == week.number - 1 or (from_semis and through == week.number - 2),
        "INVALID_GRIDIRON_WEEK",
    )
    validate_standings(rows, week.season_id, through)
    if week.phase == Phase.SEMIFINAL:
        _require(len(seed) == 4, "INVALID_GRIDIRON_SEEDS")
        pairs = [(1, 4), (2, 3)]
    elif from_semis:
        winners = []
        rounds = [
            g
            for g in _games(semifinals, week.season_id, week.number - 1)
            if g.spec.week_number == week.number - 1
        ]
        _require(len(rounds) == 2, "GRIDIRON_RESULTS_INCOMPLETE")
        for slot, (game, (home, away)) in enumerate(zip(rounds, ((1, 4), (2, 3)), strict=True), 1):
            f = game.spec
            _require(
                f.phase == Phase.SEMIFINAL
                and f.slot == slot
                and (f.home_seed, f.away_seed) == (home, away)
                and f.home_franchise_id == seed[home]
                and f.away_franchise_id == seed[away],
                "GRIDIRON_PLAYOFF_FIXTURE_CONFLICT",
            )
            winner = _winner(game)
            _require(winner, "GRIDIRON_RESULTS_INCOMPLETE")
            winners.append(home if winner == seed[home] else away)
        pairs = [tuple(sorted(winners))]
    else:
        _require(len(seed) == 2, "INVALID_GRIDIRON_SEEDS")
        pairs = [(1, 2)]
    return [_fixture(week, slot, seed[h], seed[a], h, a) for slot, (h, a) in enumerate(pairs, 1)]


def _award_id(key):
    # GAW hashes the complete delimited dedupe key. It is not a single id component.
    return "GAW-" + sha256(key.encode("utf-8")).hexdigest()


def _award_key(season_id, number, code, subject, revision):
    # Week number is scoped by season. A third 68-byte id would exceed varchar(200).
    return f"{season_id}|{number or 'SEASON'}|{code}|{subject}#r{revision}"


def _award_heads(previous, season_id):
    bad = "INVALID_GRIDIRON_AWARD"
    heads = {}
    for a in sorted(previous, key=lambda row: row.revision):
        code = a.award_code
        person = code == "MVP_POINTS_LEADER"
        weekly = code == "WEEK_GAME_BALL"
        subject = a.player_id if person else a.franchise_id
        _require(
            a.season_id == season_id
            and code in {"CHAMPION", "RUNNER_UP", "WEEK_GAME_BALL", "MVP_POINTS_LEADER"}
            and bool(subject)
            and (a.franchise_id if person else a.player_id) is None
            and a.subject_kind == ("PLAYER" if person else "FRANCHISE")
            and (a.week_id is not None) == weekly
            and type(a.revoked) is bool
            and type(a.revision) is int
            and a.revision > 0
            and re.fullmatch("[a-f0-9]{64}", a.evidence_sha)
            and a.detail
            and len(a.detail.encode("utf-16le")) <= 400,
            bad,
        )
        parts = a.dedupe_key.split("|")
        _require(len(parts) == 4 and len(a.dedupe_key) <= 200, bad)
        number = None
        if weekly:
            _require(re.fullmatch("[1-9][0-9]?", parts[1]), bad)
            number = int(parts[1])
            _require(a.week_id == gridiron_id("GWK", season_id, number), bad)
        _require(
            a.dedupe_key == _award_key(season_id, number, code, subject, a.revision)
            and a.id == _award_id(a.dedupe_key),
            bad,
        )
        key = (a.week_id, code, subject)
        prior = heads.get(key)
        _require(
            a.revision == (prior.revision + 1 if prior else 1)
            and a.supersedes_award_id == (prior.id if prior else None)
            and a.revoked == (not prior.revoked if prior else False),
            bad,
        )
        heads[key] = a
    active = [k[:2] for k, a in heads.items() if not a.revoked]
    _require(len(active) == len(set(active)), bad)
    return heads


def validate_awards(rows, season_id):
    """Validate an entire append-only history including tombstones and re-issues."""
    _award_heads(rows, season_id)
    return True


def _awards(season_id, week, codes, wanted, previous):
    heads = _award_heads(previous, season_id)
    week_id = week.id if week else None
    new = []

    def append(code, subject, revoked, prior, proof, detail):
        rev = prior.revision + 1 if prior else 1
        key = _award_key(season_id, week.number if week else None, code, subject, rev)
        person = code == "MVP_POINTS_LEADER"
        award = Award(
            _award_id(key),
            key,
            season_id,
            week_id,
            code,
            "PLAYER" if person else "FRANCHISE",
            None if person else subject,
            subject if person else None,
            rev,
            revoked,
            prior.id if prior else None,
            proof,
            detail,
        )
        new.append(award)
        heads[(week_id, code, subject)] = award

    for (wid, code, subject), a in sorted(heads.items(), key=lambda item: item[1].dedupe_key):
        if wid != week_id or code not in codes or a.revoked:
            continue
        if wanted.get(code) != (subject, a.evidence_sha, a.detail):
            append(code, subject, True, a, a.evidence_sha, "Revoked after a revised result")
    for code in sorted(wanted):
        subject, proof, detail = wanted[code]
        prior = heads.get((week_id, code, subject))
        if not prior or prior.revoked:
            append(code, subject, False, prior, proof, detail)
    return new


def awards_for_week(results, standings, week: WeekWindow, *, previous=()) -> list[Award]:
    """One winner per regular week. Tied games, byes and unplayed games have no winner."""
    if week.phase != Phase.REGULAR:
        return []
    rows = tuple(standings)
    validate_standings(rows, week.season_id, week.number)
    league_points = {r.franchise_id: r.league_points for r in rows}
    candidates = []
    for game in _games(results, week.season_id, week.number):
        if game.spec.week_id != week.id:
            continue
        _require(
            game.spec.phase == Phase.REGULAR
            and game.spec.home_franchise_id in league_points
            and game.spec.away_franchise_id in league_points,
            "INVALID_GRIDIRON_FIXTURE",
        )
        winner = _winner(game)
        if winner and game.outcome == "SIMULATED":
            margin = abs(game.home_points - game.away_points)
            candidates.append((-margin, -league_points[winner], game.spec.slot, game))
    wanted = {}
    if candidates:
        margin, _, _, best = min(candidates, key=lambda x: x[:3])
        proof = content_sha256((best.id, best.revision, best.home_points, best.away_points))
        wanted["WEEK_GAME_BALL"] = (
            best.winner_franchise_id,
            proof,
            f"Week {week.number} winning margin of {-margin} points",
        )
    return _awards(week.season_id, week, {"WEEK_GAME_BALL"}, wanted, previous)


def mvp_points(box_lines, policy: GridironPolicy) -> Decimal:
    """Exact football-only totals for one player's regular-season box lines."""
    weights = policy.awards_mvp_points_weights
    total = Fraction()
    for row in box_lines:
        _require(type(row.stat_value) is int, "INVALID_GRIDIRON_STAT")
        if row.stat_code in weights:
            total += Fraction(weights[row.stat_code]) * row.stat_value
    places = max((max(0, -v.as_tuple().exponent) for v in weights.values()), default=0)
    return canonical.round_half_up(total, places)


def _leader(games, setup, policy):
    synthetic = {p.id for p in setup.players if p.kind == PlayerKind.SYNTHETIC_PERSON}
    decisions = defaultdict(list)
    for event in setup.enrollments:
        if event.season_id == setup.season.id:
            decisions[event.player_id].append(event)
    cutoff = setup.weeks[-1].cutoff_utc
    eligible = {pid for pid in synthetic if effective_decision(decisions[pid], cutoff) == "OPT_IN"}
    per_player = defaultdict(list)
    for game in games:
        if game.spec.phase != Phase.REGULAR or game.outcome != "SIMULATED":
            continue
        week = setup.weeks[game.spec.week_number - 1]
        allowed = {
            (r.player_id, r.franchise_id)
            for r in setup.roster
            if r.player_id in eligible
            and active_in(r, setup.season.id, week.number)
            and effective_decision(decisions[r.player_id], week.cutoff_utc) == "OPT_IN"
        }
        for line in game.box:
            if (line.player_id, line.franchise_id) in allowed:
                per_player[line.player_id].append((game.id, line))
    if not per_player:
        return None

    def points(pid):
        return mvp_points((line for _, line in per_player[pid]), policy)

    leader = min(per_player, key=lambda pid: (-Fraction(points(pid)), pid))
    stats = sorted((game_id, line.stat_code, line.stat_value) for game_id, line in per_player[leader])
    return leader, content_sha256(stats), f"Regular season total of {points(leader)} points"


def leaderboard_allowed(setup, policy, cards_enabled):
    return (
        policy.individual_leaderboard_enabled
        and policy.individual_leaderboard_confirmed
        and cards_enabled is True
        and setup.league.mode == LeagueMode.FIXTURE
    )


def season_awards(
    results, setup: Setup, policy: GridironPolicy, *, previous=(), cards_enabled=False
) -> list[Award]:
    """Call on the last week only. Champion and runner-up require a decided final."""
    season = setup.season
    members = _season_members(setup)
    games = _games(results, season.id, len(setup.weeks))
    wanted = {}
    if season.playoff_franchises:
        finals = [g for g in games if g.spec.phase == Phase.FINAL]
        _require(len(finals) == 1, "GRIDIRON_RESULTS_INCOMPLETE")
        game = finals[0]
        fx = game.spec
        _require(
            fx.week_id == setup.weeks[-1].id
            and fx.slot == 1
            and fx.home_franchise_id in members
            and fx.away_franchise_id in members
            and 1 <= fx.home_seed < fx.away_seed <= season.playoff_franchises,
            "INVALID_GRIDIRON_FIXTURE",
        )
        winner = _winner(game)
        if winner:
            other = fx.away_franchise_id if winner == fx.home_franchise_id else fx.home_franchise_id
            proof = content_sha256((game.id, game.revision, game.outcome, winner, game.tiebreak_rule))
            suffix = (
                " by higher seed"
                if game.tiebreak_rule in ("HIGHER_SEED", "HIGHER_SEED_BY_VOID")
                else ""
            )
            wanted["CHAMPION"] = (winner, proof, "Season champion" + suffix)
            wanted["RUNNER_UP"] = (other, proof, "Season runner-up")
    if leaderboard_allowed(setup, policy, cards_enabled) and (leader := _leader(games, setup, policy)):
        wanted["MVP_POINTS_LEADER"] = leader
    return _awards(season.id, None, {"CHAMPION", "RUNNER_UP", "MVP_POINTS_LEADER"}, wanted, previous)
