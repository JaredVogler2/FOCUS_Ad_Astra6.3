"""Immutable, scope-bound SQL game results for the isolated league worker.

The host supplies the domain constructors and engine checks. The procedure
validates the actual inserted relations, then the reader verifies the stored
bytes and reconstruction before the same transaction can commit.
"""

from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC
from hashlib import sha256

from focus.codec import canonical_bytes, content_sha256
from focus.data.gridiron_setup import GridironIdempotencyConflict, map_error
from focus.data.gridiron_store import _id
from focus.data.sql import SqlError, bulk_insert
from focus.data.sql_store import SqlStore
from focus.timebase import as_utc

# Field order is shared between the writer and the explicit-column reader.
_HEADER = {
    "GameResultId": "id",
    "Revision": "revision",
    "RatingRunId": "rating_run_id",
    "Outcome": "outcome",
    "EngineVersion": "engine_version",
    "SupersedesGameResultId": "supersedes",
    "Seed": "seed",
    "HomePoints": "home_points",
    "AwayPoints": "away_points",
    "WentToOvertime": "went_to_overtime",
    "WinnerFranchiseId": "winner_franchise_id",
    "TiebreakRule": "tiebreak_rule",
    "PlayCount": "play_count",
    "PlayLogSha": "play_log_sha",
    "BoxScoreSha": "box_sha",
    "LineupSha": "lineup_sha",
    "ReasonCode": "reason_code",
}
_SLOT = {
    "FranchiseId": "franchise_id",
    "Side": "side",
    "PositionCode": "position",
    "SlotNumber": "slot",
    "PlayerId": "player_id",
    "SquadKind": "squad_kind",
    "IsTwoWay": "two_way",
    "FitRatingAtKickoff": "fit",
    "SelectionRank": "selection_rank",
}
_PLAY = {
    "PlayNumber": "number",
    "Quarter": "quarter",
    "ClockSecondsRemaining": "clock",
    "PossessionFranchiseId": "possession",
    "DefenseFranchiseId": "defense",
    "Down": "down",
    "DistanceToGo": "distance",
    "YardLine": "yard_line",
    "EndYardLine": "end_yard_line",
    "PlayType": "play_type",
    "Outcome": "outcome",
    "YardsGained": "yards",
    "FirstDown": "first_down",
    "PointsScored": "points",
    "ScoringFranchiseId": "scoring_franchise",
    "HomePointsAfter": "home_after",
    "AwayPointsAfter": "away_after",
    "ActorPlayerId": "actor",
    "TargetPlayerId": "target",
    "DefenderPlayerId": "defender",
    "RngDigest": "rng_digest",
    "Description": "description",
    "PlaySha": "play_sha",
}
_BOX = {
    "PlayerId": "player_id",
    "FranchiseId": "franchise_id",
    "StatCode": "stat_code",
    "StatValue": "stat_value",
    "DisplayOrder": "display_order",
}
_CHILDREN = (("LineupSlot", "slots", _SLOT), ("Play", "plays", _PLAY), ("BoxStat", "box", _BOX))


class GameInvariantError(SqlError):
    """Retain the SQL rule number without exposing a driver message or row content."""

    def __init__(self, number=None):
        super().__init__("GRIDIRON_SIM_INVARIANT", number)


def _require(ok):
    if not ok:
        raise GameInvariantError()


def _record(obj, fields):
    row = {}
    for column, name in fields.items():
        value = getattr(obj, name)
        row[column] = str(value) if isinstance(value, str) else value
    return row


def _rows(result, now):
    yield (
        "GameResult",
        [{**_record(result, _HEADER), "FixtureId": result.spec.id, "CreatedAtUtc": as_utc(now)}],
    )
    for table, name, fields in _CHILDREN:
        children = getattr(result, name)
        if children:
            yield table, [{"GameResultId": result.id, **_record(item, fields)} for item in children]


def _names(alias, fields):
    return ",".join(f"{alias}.[{column}]" for column in fields)


def _decode(row, fields):
    return {key: value for key, value in zip(fields.values(), row, strict=True)}


def _identity(result, league):
    f = result.spec
    rev = result.revision
    _require(
        type(rev) is int
        and rev >= 1
        and f.id == _id("GFX", f.season_id, str(f.week_number), str(f.slot))
        and f.week_id == _id("GWK", f.season_id, str(f.week_number))
        and result.id == _id("GGR", f.id, str(rev))
        and result.supersedes == (_id("GGR", f.id, str(rev - 1)) if rev > 1 else None)
    )
    if result.outcome == "SIMULATED":
        material = "|".join(
            (
                "gridiron-seed",
                result.engine_version,
                league,
                f.season_id,
                str(f.week_number),
                str(f.slot),
            )
        )
        seed = int.from_bytes(sha256(material.encode()).digest()[:8], "big") & 0x7FFF_FFFF_FFFF_FFFF
        _require(
            result.seed == seed
            and type(result.play_count) is int
            and result.play_count > 0
            and result.home_points is not None
            and result.away_points is not None
            and result.reason_code is None
            and result.went_to_overtime is not None
        )
        return
    _require(
        all(
            v is None
            for v in (
                result.seed,
                result.home_points,
                result.away_points,
                result.play_count,
                result.went_to_overtime,
                result.play_log_sha,
                result.box_sha,
                result.lineup_sha,
            )
        )
        and not (result.slots or result.plays or result.box or result.guard_reached)
    )
    advance = result.outcome == "RATING_UNKNOWN" and f.phase != "REGULAR"
    _require(
        result.winner_franchise_id == (f.home_franchise_id if advance else None)
        and result.tiebreak_rule == ("HIGHER_SEED_BY_VOID" if advance else None)
    )
    if result.outcome == "VOIDED":
        _require(rev > 1 and result.reason_code == "VOIDED_BY_REVIEW")
    else:
        _require(
            result.outcome == "RATING_UNKNOWN"
            and result.reason_code
            in {"HOME_RATING_UNKNOWN", "AWAY_RATING_UNKNOWN", "BOTH_RATINGS_UNKNOWN"}
        )


def _box(result):
    if result.outcome != "SIMULATED":
        _require(not result.box)
        return
    _require(
        result.box
        and result.box_sha
        == content_sha256(sorted((b.player_id, b.stat_code, b.stat_value) for b in result.box))
    )
    teams = {result.spec.home_franchise_id, result.spec.away_franchise_id}
    _require(all(b.franchise_id in teams and b.display_order == i for i, b in enumerate(result.box, 1)))


def _verify(result, *, purged=False):
    """Recompute P25-16 and P25-17 from the retained rows. No replay treatment for a partial log."""
    _box(result)
    if result.outcome != "SIMULATED":
        _require(not (result.slots or result.plays))
        return
    home, away = result.spec.home_franchise_id, result.spec.away_franchise_id
    ordered = sorted(result.slots, key=lambda s: (s.franchise_id != home, s.side, s.position, s.slot))
    _require(len(ordered) == 48 and result.lineup_sha == content_sha256(ordered))
    players = {(s.franchise_id, s.player_id) for s in ordered}
    _require(all((b.franchise_id, b.player_id) in players for b in result.box))
    counts = Counter(s.player_id for s in ordered)
    # These checks still apply after the log and personal evidence are purged.
    _require(len(players) == len(counts))
    ranks = Counter()
    kinds = {}
    for s in ordered:
        ranks[s.franchise_id, s.side] += 1
        _require(
            s.franchise_id in (home, away)
            and s.two_way == (counts[s.player_id] > 1)
            and s.squad_kind in ("PERSON_SQUAD", "AVATAR_SQUAD")
            and s.squad_kind == kinds.setdefault(s.franchise_id, s.squad_kind)
            and (s.fit is None) == (s.squad_kind == "AVATAR_SQUAD")
            and s.selection_rank == ranks[s.franchise_id, s.side]
        )
    _require(set(kinds) == {home, away})
    if purged:
        _require(not result.plays)
        return
    _require(len(result.plays) == result.play_count)
    rows = []
    for number, p in enumerate(result.plays, 1):
        _require(
            p.number == number
            and {p.possession, p.defense} == {home, away}
            and (p.scoring_franchise in {home, away} if p.points else p.scoring_franchise is None)
            and (p.possession, p.actor) in players
            and (
                p.target is None
                or (p.defense if p.play_type == "KICKOFF" else p.possession, p.target) in players
            )
            and (p.defender is None or (p.defense, p.defender) in players)
        )
        row = {k: getattr(p, k) for k in _PLAY.values() if k != "play_sha"}
        _require(p.play_sha == content_sha256(row))
        rows.append(row)
    _require(result.play_log_sha == content_sha256(rows))


class SqlGames:
    """Worker reads and writes. No caller-specified table or column enters SQL."""

    def __init__(self, scope: str, store: SqlStore, *, contracts, guard=None, validate=None):
        if type(scope) is not str or not scope or len(scope.encode("utf-16-le")) > 256:
            raise SqlError("SCOPE_MISMATCH")
        self.scope = scope
        self.store = store
        self.contracts = contracts
        self.guard = guard
        self.validate = validate

    @contextmanager
    def _transaction(self, scope):
        if scope != self.scope:
            raise SqlError("SCOPE_MISMATCH")
        try:
            with self.store.transaction() as cur:
                yield cur
        except GameInvariantError:
            raise
        except SqlError as exc:
            if (
                exc.number in range(52031, 52042)
                or exc.number in (547, 2601, 2627)
                or exc.code
                in {
                    "REQUIRED_VALUE_MISSING",
                    "INVALID_INTEGER",
                    "INVALID_BIT",
                    "INVALID_TEXT",
                    "INVALID_LENGTH",
                    "INVALID_DECIMAL",
                    "DECIMAL_OUT_OF_RANGE",
                    "UNVERIFIED_CODEPAGE",
                }
            ):
                raise GameInvariantError(exc.number) from None
            mapped = map_error(exc)
            if mapped is exc:
                raise
            raise mapped from None
        except (ValueError, TypeError, KeyError, AssertionError):
            raise GameInvariantError() from None

    def _table(self, name):
        return self.store.resolve("gridiron." + name)

    def _scope(self):
        return self.scope, bytearray(self.scope.encode("utf-16-le"))

    def _fixture(self, cur, fixture_id):
        cur.execute(
            f"""
         SELECT f.FixtureId,f.SeasonId,f.WeekId,w.WeekNumber,f.Slot,f.Phase,
                f.HomeFranchiseId,f.AwayFranchiseId,f.HomeSeed,f.AwaySeed,
                l.LeagueId,l.Mode,s.ClosedAtUtc,w.State,w.CurrentRatingRunId,w.EvidenceCutoffUtc
         FROM {self._table("Fixture")} f WITH (HOLDLOCK)
         JOIN {self._table("Week")} w WITH (HOLDLOCK) ON w.WeekId=f.WeekId AND w.SeasonId=f.SeasonId AND w.Phase=f.Phase
         JOIN {self._table("Season")} s WITH (HOLDLOCK) ON s.SeasonId=f.SeasonId
         JOIN {self._table("League")} l ON l.LeagueId=s.LeagueId
         WHERE f.FixtureId=%s AND l.ScopeKey=%s AND CONVERT(varbinary(256),l.ScopeKey)=%s
        """,
            (fixture_id, *self._scope()),
        )
        row = cur.fetchone()
        if not row or row[0] != fixture_id:
            raise SqlError("GRIDIRON_FIXTURE_UNKNOWN")
        spec = self.contracts.FixtureSpec(*row[:5], self.contracts.Phase(row[5]), *row[6:10])
        return spec, *row[10:]

    def _header(self, spec, columns):
        values = _decode(columns, _HEADER)
        count = values["play_count"]
        guarded = bool(self.guard and count and self.guard(count))
        return self.contracts.GameResult(spec=spec, guard_reached=guarded, **values)

    def _children(self, cur, result):
        kind = self.contracts
        constructors = (kind.LineupSlot, kind.Play, kind.BoxLine)
        parts = {}
        for (table, name, fields), constructor in zip(_CHILDREN, constructors, strict=True):
            cur.execute(
                f"""
                SELECT {_names("d", fields)} FROM {self._table(table)} d WITH (HOLDLOCK)
                WHERE d.GameResultId=%s
            """,
                (result.id,),
            )
            parts[name] = [constructor(**_decode(row, fields)) for row in cur.fetchall()]
        parts["slots"].sort(
            key=lambda s: (s.franchise_id != result.spec.home_franchise_id, s.side, s.position, s.slot)
        )
        parts["plays"].sort(key=lambda p: p.number)
        parts["box"].sort(key=lambda b: b.display_order)
        return replace(result, **{k: tuple(v) for k, v in parts.items()})

    def _read(self, cur, fixture, revision):
        spec, league, _, closed, state, _, _ = fixture
        version = "AND g.Revision=%s" if revision is not None else ""
        params = (spec.id,) if revision is None else (spec.id, revision)
        cur.execute(
            f"""
          SELECT TOP (1) {_names("g", _HEADER)},g.CreatedAtUtc,r.WeekId,r.Outcome
          FROM {self._table("GameResult")} g WITH (HOLDLOCK)
          JOIN {self._table("RatingRun")} r ON r.RatingRunId=g.RatingRunId
          WHERE g.FixtureId=%s {version} ORDER BY g.Revision DESC
        """,
            params,
        )
        row = cur.fetchone()
        if not row:
            return None, None
        _require(row[-2:] == (spec.week_id, "FROZEN"))
        result = self._header(spec, row[:-3])
        _identity(result, league)
        result = self._children(cur, result)
        absent = result.outcome == "SIMULATED" and not result.plays
        _require(not absent or (closed is not None and state == "CLOSED"))
        _verify(result, purged=absent)
        if self.validate and not absent:
            self.validate(result)
        return result, row[-3].replace(tzinfo=UTC)

    def game_result(self, scope, fixture_id, revision=None):
        """Historical revisions remain replayable even after a newer rating run."""
        with self._transaction(scope) as cur:
            _require(revision is None or type(revision) is int and revision > 0)
            fixture = self._fixture(cur, fixture_id)
            return self._read(cur, fixture, revision)[0]

    def _verify_subjects(self, cur, result, league, mode):
        """Prove eligibility at insertion only. Later erasure cannot change a frozen replay."""
        spec = result.spec
        home, away = spec.home_franchise_id, spec.away_franchise_id
        cur.execute(
            f"""
            SELECT FranchiseId,Status FROM {self._table("FranchiseRating")} WITH (HOLDLOCK)
            WHERE RatingRunId=%s AND FranchiseId IN (%s,%s)
        """,
            (result.rating_run_id, home, away),
        )
        status = dict(cur.fetchall())
        _require(set(status) == {home, away})
        unknown = status[home] == "UNKNOWN", status[away] == "UNKNOWN"
        if result.outcome == "VOIDED":
            return
        if any(unknown):
            reason = (
                "BOTH_RATINGS_UNKNOWN"
                if all(unknown)
                else "HOME_RATING_UNKNOWN"
                if unknown[0]
                else "AWAY_RATING_UNKNOWN"
            )
            _require(result.outcome == "RATING_UNKNOWN" and result.reason_code == reason)
            return
        _require(result.outcome == "SIMULATED")
        cur.execute(
            f"""
            SELECT s.SquadKind,p.PlayerKind,p.LeagueId
            FROM {self._table("LineupSlot")} s
            JOIN {self._table("Player")} p WITH (HOLDLOCK) ON p.PlayerId=s.PlayerId
            WHERE s.GameResultId=%s
        """,
            (result.id,),
        )
        rows = cur.fetchall()
        _require(len(rows) == 48)
        person_kind = {"FIXTURE": "SYNTHETIC_PERSON", "LIVE_PERSONAL": "ENROLLED_PERSON"}.get(mode)
        for squad, kind, owner in rows:
            _require(owner == league and kind == ("AVATAR" if squad == "AVATAR_SQUAD" else person_kind))
        if not any(squad == "PERSON_SQUAD" for squad, _, _ in rows):
            return
        # Complete overlays only. No player evidence is touched for an avatar-only contest.
        cur.execute(
            f"""
            SELECT s.FitRatingAtKickoff,r.Status,f.FitRating,c.Decision
            FROM {self._table("LineupSlot")} s
            JOIN {self._table("Week")} w ON w.WeekId=%s
            LEFT JOIN {self._table("PlayerRating")} r WITH (HOLDLOCK)
              ON r.RatingRunId=w.CurrentRatingRunId AND r.PlayerId=s.PlayerId AND r.FranchiseId=s.FranchiseId
            LEFT JOIN {self._table("PlayerPositionFit")} f WITH (HOLDLOCK)
              ON f.RatingRunId=r.RatingRunId AND f.PlayerId=r.PlayerId AND f.PositionCode=s.PositionCode
            OUTER APPLY (
                SELECT TOP (1) e.Decision FROM {self._table("Enrollment")} e WITH (HOLDLOCK)
                WHERE e.SeasonId=w.SeasonId AND e.PlayerId=s.PlayerId AND e.EffectiveAtUtc<=w.EvidenceCutoffUtc
                ORDER BY e.EffectiveAtUtc DESC,e.DecisionAtUtc DESC,e.EnrollmentId DESC
            ) c
            WHERE s.GameResultId=%s AND s.SquadKind='PERSON_SQUAD'
        """,
            (spec.week_id, result.id),
        )
        profiles = cur.fetchall()
        _require(len(profiles) == sum(squad == "PERSON_SQUAD" for squad, _, _ in rows))
        _require(
            all(
                status == "READY" and consent == "OPT_IN" and fit is not None and kickoff == fit
                for kickoff, status, fit, consent in profiles
            )
        )

    def write_game_result(self, scope, result, slots=None, plays=None, box=None, *, now):
        """Append one revision, or acknowledge an exact replay. Hold the week through readback."""
        with self._transaction(scope) as cur:
            result = replace(
                result,
                **{
                    k: tuple(v)
                    for k, v in (("slots", slots), ("plays", plays), ("box", box))
                    if v is not None
                },
            )
            cur.execute(
                """
                DECLARE @rc int;
                EXEC @rc=sp_getapplock @Resource=%s,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
                IF @rc < 0 THROW 52006,'GRIDIRON_LOCK_UNAVAILABLE',1;
            """,
                ("GRIDIRON_WEEK:" + result.spec.week_id,),
            )
            fixture = self._fixture(cur, result.spec.id)
            spec, league, mode, closed, state, head, cutoff = fixture
            _require(spec == result.spec and type(result.revision) is int and result.revision > 0)
            prior, _ = self._read(cur, fixture, result.revision)
            if prior is not None:
                if prior.outcome == "SIMULATED" and not prior.plays and result.plays:
                    # Retention never permits recreating a deleted log.
                    _verify(result)
                    result = replace(result, plays=())
                if result != prior:
                    raise GridironIdempotencyConflict("GRIDIRON_IDEMPOTENCY_CONFLICT", 52010)
                return False
            if closed is not None or state != "RATING_FROZEN" or result.rating_run_id != head:
                raise SqlError("GRIDIRON_VERSION_CONFLICT", 52020)
            _require(as_utc(now) >= cutoff.replace(tzinfo=UTC))
            _identity(result, league)
            cur.execute(
                f"""
                SELECT TOP (1) GameResultId,Revision,RatingRunId
                FROM {self._table("GameResult")} WITH (HOLDLOCK)
                WHERE FixtureId=%s ORDER BY Revision DESC
            """,
                (spec.id,),
            )
            last = cur.fetchone()
            _require(
                result.revision == (last[1] + 1 if last else 1)
                and result.supersedes == (last[0] if last else None)
                and (not last or last[2] != head or result.outcome == "VOIDED")
            )
            for table, rows in _rows(result, now):
                bulk_insert(cur, self.store.catalog, "gridiron." + table, rows)
            cur.execute(f"""EXEC {self._table("usp_CheckGameResult")} %s""", (result.id,))
            self._verify_subjects(cur, result, league, mode)
            saved, created = self._read(cur, fixture, result.revision)
            _require(saved == result and created == as_utc(now))
            return True

    def current_results(self, scope, season_id, through_week, *, include_box=False):
        """Current heads only, in week/slot order. No play logs for standings or awards."""
        with self._transaction(scope) as cur:
            _require(type(through_week) is int and through_week >= 0 and type(include_box) is bool)
            cur.execute(
                f"""
                SELECT s.SeasonId FROM {self._table("Season")} s WITH (HOLDLOCK)
                JOIN {self._table("League")} l ON l.LeagueId=s.LeagueId
                WHERE s.SeasonId=%s AND l.ScopeKey=%s AND CONVERT(varbinary(256),l.ScopeKey)=%s
            """,
                (season_id, *self._scope()),
            )
            if cur.fetchone() != (season_id,):
                raise SqlError("GRIDIRON_SEASON_UNKNOWN")
            cur.execute(
                f"""
                SELECT f.FixtureId,f.SeasonId,f.WeekId,w.WeekNumber,f.Slot,f.Phase,
                       f.HomeFranchiseId,f.AwayFranchiseId,f.HomeSeed,f.AwaySeed,
                       l.LeagueId,{_names("g", _HEADER)}
                FROM {self._table("vCurrentGameResult")} f WITH (HOLDLOCK)
                JOIN {self._table("Week")} w WITH (HOLDLOCK) ON w.WeekId=f.WeekId AND w.SeasonId=f.SeasonId
                     AND w.CurrentRatingRunId=f.RatingRunId AND w.Phase=f.Phase
                JOIN {self._table("Season")} s ON s.SeasonId=f.SeasonId
                JOIN {self._table("League")} l ON l.LeagueId=s.LeagueId
                JOIN {self._table("GameResult")} g ON g.GameResultId=f.GameResultId
                WHERE f.SeasonId=%s AND w.WeekNumber<=%s AND l.ScopeKey=%s AND CONVERT(varbinary(256),l.ScopeKey)=%s
                ORDER BY w.WeekNumber,f.Slot
            """,
                (season_id, through_week, *self._scope()),
            )
            results = []
            for row in cur.fetchall():
                _require(row[1] == season_id)
                spec = self.contracts.FixtureSpec(*row[:5], self.contracts.Phase(row[5]), *row[6:10])
                result = self._header(spec, row[11:])
                _identity(result, row[10])
                results.append(result)
            if include_box and results:
                # Use the exact ids already scope-checked in this transaction, in one bounded query.
                cur.execute(
                    f"""
                    SELECT b.GameResultId,{_names("b", _BOX)}
                    FROM {self._table("BoxStat")} b WITH (HOLDLOCK)
                    JOIN OPENJSON(%s) WITH (GameResultId varchar(80) '$') AS i ON b.GameResultId=i.GameResultId
                    ORDER BY b.GameResultId,b.DisplayOrder
                """,
                    (canonical_bytes([r.id for r in results]).decode(),),
                )
                boxes = defaultdict(list)
                for row in cur.fetchall():
                    boxes[row[0]].append(self.contracts.BoxLine(**_decode(row[1:], _BOX)))
                results = [replace(r, box=tuple(boxes[r.id])) for r in results]
                for r in results:
                    _box(r)
            return tuple(results)
