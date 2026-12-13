"""Policy-gated leagues, local production weeks and verified synthetic roster setup."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, localcontext
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
    avatar_squad,
    effective_decision,
    formation_slots,
    validate_entry,
)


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
