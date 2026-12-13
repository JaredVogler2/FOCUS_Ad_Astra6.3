"""Gridiron demonstration setup. No FOCUS facts, people or results are read or changed."""

from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from typing import Literal, Protocol

from focus.cli import gridiron_policy_projection
from focus.codec import Record, canonical_bytes, decode_canonical, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.ids import require_id
from focus.policy import Policy, policy_hashes
from focus.timebase import as_utc


def _text(value: str, width: int, *, ascii_only: bool = False):
    if (
        not value
        or value != value.strip()
        or "\0" in value
        or len(value.encode("utf-16-le")) > 2 * width
        or (ascii_only and not value.isascii())
    ):
        raise SqlError("INVALID_GRIDIRON_TEXT")


def _id(prefix, *parts):
    """S14's UTF-8 natural key is shared by setup rows and their SQL foreign keys."""
    if any(not part or "|" in part or not part.isprintable() for part in parts):
        raise SqlError("INVALID_ID_COMPONENT")
    return prefix + "-" + sha256("|".join(parts).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class League(Record):
    scope: str
    code: str
    title: str
    mode: Literal["FIXTURE", "LIVE_TEAM", "LIVE_PERSONAL"]
    timezone: str
    created_by: str

    def __post_init__(self):
        Record.__post_init__(self)
        _text(self.scope, 128)
        _text(self.code, 40, ascii_only=True)
        _text(self.title, 100)
        _text(self.timezone, 64, ascii_only=True)
        _text(self.created_by, 128)

    @property
    def id(self) -> str:
        return _id("GLG", self.scope, self.code)


@dataclass(frozen=True, slots=True)
class Season(Record):
    league_id: str
    code: str
    title: str
    policy_id: str
    start_iso_week: str
    regular_weeks: int
    playoff_franchises: int
    franchise_count: int

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.league_id, "GLG")
        require_id(self.policy_id, "GPO")
        _text(self.code, 40, ascii_only=True)
        _text(self.title, 100)
        try:
            year, week, _ = date.fromisoformat(self.start_iso_week + "-1").isocalendar()
        except ValueError:
            raise SqlError("INVALID_GRIDIRON_WEEK") from None
        if self.start_iso_week != f"{year:04d}-W{week:02d}" or not 1000 <= year <= 2999:
            raise SqlError("INVALID_GRIDIRON_WEEK")
        if not (
            1 <= self.regular_weeks <= 52
            and 2 <= self.franchise_count <= 32767
            and self.playoff_franchises in (0, 2, 4)
            and self.playoff_franchises <= self.franchise_count
        ):
            raise SqlError("INVALID_GRIDIRON_SEASON")

    @property
    def id(self) -> str:
        return _id("GSN", self.league_id, self.code)


class GridironRepository(Protocol):
    def setup_demo(self, policy: Policy, league: League, season: Season) -> None: ...
    def league(self, scope: str, league_id: str) -> League | None: ...
    def season(self, scope: str, season_id: str) -> Season | None: ...


_LEAGUE = "ScopeKey,LeagueCode,Title,Mode,SiteTimezone,CreatedBy"
_SEASON = "LeagueId,SeasonCode,Title,GridironPolicyId,StartIsoWeek,RegularWeeks,PlayoffFranchises,FranchiseCount"


def _season_definition(row):
    """Match the SQL definition projection. Only the worker may close a season."""
    return {k: v for k, v in row.items() if k != "closed_at_utc"}


class Gridiron:
    def __init__(self, store: FixtureStore | SqlStore):
        self.store = store

    def setup_demo(self, policy: Policy, league: League, season: Season) -> None:
        """Atomically register a fixture revision, league and season. Replays must agree."""
        raw = canonical_bytes(policy.content_document)
        doc = strict_loads(raw)
        if (
            league.mode != "FIXTURE"
            or (
                league.scope != policy.scope
                and (policy.scope, league.scope) != ("DEMO", "SITE=DEMO;PROGRAM=787")
            )
            or season.league_id != league.id
            or season.policy_id != "GPO-" + policy.content_sha
            or policy.mode != "fixture"
            or policy.purpose != "GRIDIRON"
            or (doc["scope"], doc["mode"], doc["purpose"], doc["revision"], doc["policy_key"])
            != (policy.scope, "fixture", "GRIDIRON", policy.revision, policy.policy_key)
            or policy_hashes(doc) != (policy.semantic_sha, policy.content_sha)
        ):
            raise SqlError("GRIDIRON_SETUP_MISMATCH")
        store = self.store
        if isinstance(store, FixtureStore):
            with store.transaction("gridiron:" + league.scope) as state:
                policies = state.setdefault("policies", {})
                for prior in policies.values():
                    if (prior["policy_key"], prior["revision"]) == (
                        policy.policy_key,
                        policy.revision,
                    ) and prior != doc:
                        raise SqlError("POLICY_REVISION_CONFLICT")
                policies[season.policy_id] = doc
                for name, item in (("League", league), ("Season", season)):
                    record = strict_loads(canonical_bytes(item))
                    stored = state.setdefault(name, {}).setdefault(item.id, record)
                    if (_season_definition(stored) if name == "Season" else stored) != record:
                        raise SqlError("GRIDIRON_SETUP_CONFLICT")
            return
        policies = store.resolve("gridiron.Policy")
        with store.transaction() as cur:
            cur.execute(
                f"SELECT GridironPolicyId,ContentSha,Payload FROM {policies} WITH (UPDLOCK,HOLDLOCK) WHERE ScopeKey=%s AND PolicyKey=%s AND Revision=%s",
                (policy.scope, policy.policy_key, policy.revision),
            )
            prior = cur.fetchone()
            if prior and prior != (season.policy_id, policy.content_sha, raw):
                raise SqlError("POLICY_REVISION_CONFLICT")
            if not prior:
                projected = gridiron_policy_projection(policy)
                effective = as_utc(datetime.fromisoformat(doc["effective_from_utc"])).replace(
                    tzinfo=None
                )
                cur.execute(
                    f"""INSERT INTO {policies} (GridironPolicyId,PolicyKey,Revision,ScopeKey,Status,PlayerCardsEnabled,
                    PublicIndividualLeaderboards,EngineVersion,ContentSha,Payload,EffectiveFromUtc)
                    VALUES (%s,%s,%s,%s,'DEMONSTRATION',%s,%s,%s,%s,%s,%s)""",
                    (
                        season.policy_id,
                        policy.policy_key,
                        policy.revision,
                        policy.scope,
                        projected.player_cards_enabled,
                        projected.individual_leaderboard_enabled,
                        projected.sim_engine_version,
                        policy.content_sha,
                        bytearray(raw),
                        effective.isoformat(),
                    ),
                )
            for name, columns, item, values in (
                (
                    "League",
                    _LEAGUE,
                    league,
                    (
                        league.scope,
                        league.code,
                        league.title,
                        league.mode,
                        league.timezone,
                        league.created_by,
                    ),
                ),
                (
                    "Season",
                    _SEASON,
                    season,
                    (
                        season.league_id,
                        season.code,
                        season.title,
                        season.policy_id,
                        season.start_iso_week,
                        season.regular_weeks,
                        season.playoff_franchises,
                        season.franchise_count,
                    ),
                ),
            ):
                target = store.resolve("gridiron." + name)
                cur.execute(
                    f"SELECT {columns} FROM {target} WITH (UPDLOCK,HOLDLOCK) WHERE {name}Id=%s",
                    (item.id,),
                )
                prior = cur.fetchone()
                if prior and prior != values:
                    raise SqlError("GRIDIRON_SETUP_CONFLICT")
                if not prior:
                    params = (item.id, *values)
                    placeholders = ",".join(["%s"] * len(params))
                    cur.execute(
                        f"INSERT INTO {target} ({name}Id,{columns}) VALUES ({placeholders})", params
                    )

    def league(self, scope: str, league_id: str) -> League | None:
        require_id(league_id, "GLG")
        store = self.store
        if isinstance(store, FixtureStore):
            row = store.get("gridiron:" + scope).get("League", {}).get(league_id)
            return decode_canonical(canonical_bytes(row), League) if row else None
        with store.transaction() as cur:
            cur.execute(
                f"SELECT {_LEAGUE} FROM {store.resolve('gridiron.League')} WHERE ScopeKey=%s AND LeagueId=%s",
                (scope, league_id),
            )
            row = cur.fetchone()
            return League(*row) if row and row[0] == scope else None

    def season(self, scope: str, season_id: str) -> Season | None:
        require_id(season_id, "GSN")
        store = self.store
        if isinstance(store, FixtureStore):
            row = store.get("gridiron:" + scope).get("Season", {}).get(season_id)
            return decode_canonical(canonical_bytes(_season_definition(row)), Season) if row else None
        with store.transaction() as cur:
            columns = ",".join("s." + name for name in _SEASON.split(","))
            cur.execute(
                f"""SELECT {columns},l.ScopeKey FROM {store.resolve("gridiron.Season")} s
                JOIN {store.resolve("gridiron.League")} l ON s.LeagueId=l.LeagueId WHERE s.SeasonId=%s AND l.ScopeKey=%s""",
                (season_id, scope),
            )
            row = cur.fetchone()
            return Season(*row[:-1]) if row and row[-1] == scope else None
