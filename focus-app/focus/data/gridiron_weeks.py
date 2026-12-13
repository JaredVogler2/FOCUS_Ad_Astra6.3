"""Scoped SQL league weeks and leases. Procedure-owned heads, immutable fixtures and awards."""

from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from focus.codec import CodecError, canonical_bytes, strict_loads
from focus.data.gridiron_setup import GridironVersionConflict, map_error
from focus.data.sql import SqlError, bulk_insert
from focus.timebase import as_utc


def _require(condition, code="GRIDIRON_WEEK_READBACK_FAILED", number=None):
    if not condition:
        raise SqlError(code, number)


def _text(s, n):
    return isinstance(s, str) and 0 < len(s) <= n and s == s.strip() and s.isascii() and s.isprintable()


def _natural_id(prefix, *parts):
    return prefix + "-" + sha256("|".join(map(str, parts)).encode()).hexdigest()


def _stamp(now):
    return as_utc(now).replace(tzinfo=None).isoformat()


def _utc(value):
    return value.replace(tzinfo=UTC) if value else None


@dataclass(frozen=True, slots=True)
class WeekHead:
    id: str
    season_id: str
    number: int
    phase: str
    state: str
    version: int
    current_rating_run_id: str | None
    revision: int
    start_utc: datetime
    end_utc: datetime
    cutoff_utc: datetime
    iso_week: str


@dataclass(frozen=True, slots=True)
class WeekRun:
    id: str
    week_id: str
    key: str
    trigger_kind: str
    status: str
    owner: str | None
    lease_until: datetime | None
    attempts: int
    version: int
    receipt: dict | None
    error_code: str | None


def claim(existing, week_id, key, trigger_kind, owner, lease_seconds, *, now, max_attempts):
    """Share lease decisions with the file worker. Retain the original trigger on recovery."""
    _require(
        _text(key, 128)
        and _text(owner, 128)
        and trigger_kind in ("COMMAND", "PIPELINE", "REVISION")
        and type(max_attempts) is int
        and 1 <= max_attempts <= 3
        and type(lease_seconds) is int
        and lease_seconds > 0,
        "GRIDIRON_WEEK_LEASE_INVALID",
    )
    now = as_utc(now)
    ident = _natural_id("GWR", week_id, key)
    attempts = version = 0
    if existing:
        _require(
            (existing.id, existing.week_id, existing.key) == (ident, week_id, key),
            "GRIDIRON_IDEMPOTENCY_CONFLICT",
            52010,
        )
        if existing.status in ("completed", "not_due"):
            _require(existing.receipt is not None, "GRIDIRON_WEEK_RECEIPT_MISSING")
            return existing
        _require(existing.status in ("running", "queued", "failed"), "GRIDIRON_WEEK_LEASE_INVALID")
        if existing.status == "running":
            _require(
                existing.lease_until is not None and existing.lease_until <= now, "GRIDIRON_WEEK_BUSY"
            )
        trigger_kind = existing.trigger_kind
        attempts = existing.attempts
        version = existing.version
    _require(attempts < max_attempts, "GRIDIRON_WEEK_ATTEMPTS_EXHAUSTED")
    return WeekRun(
        ident,
        week_id,
        key,
        trigger_kind,
        "running",
        owner,
        now + timedelta(seconds=lease_seconds),
        attempts + 1,
        version + 1,
        None,
        None,
    )


def finish(existing, run, status, receipt, *, now, error_code=None):
    _require(
        status in ("completed", "not_due", "failed")
        and isinstance(receipt, dict)
        and (error_code is None or _text(error_code, 64))
        and (status != "failed" or error_code),
        "GRIDIRON_WEEK_RECEIPT_INVALID",
    )
    _require(
        existing == run
        and run.status == "running"
        and run.owner
        and run.lease_until
        and as_utc(now) < run.lease_until,
        "GRIDIRON_WEEK_LEASE_LOST",
    )
    return replace(
        run,
        status=status,
        receipt=strict_loads(canonical_bytes(receipt)),
        error_code=error_code,
        owner=None,
        lease_until=None,
        version=run.version + 1,
    )


@dataclass(frozen=True, slots=True)
class _Season:
    id: str
    league_id: str
    regular: int
    playoffs: int
    count: int
    closed: datetime | None
    mode: str
    cards: bool
    leaderboard: bool


def _fixture_count(week, season):
    if week.phase == "REGULAR":
        return season.count // 2
    return season.playoffs // 2 if week.phase == "SEMIFINAL" else 1


def _fixture_rows(week, season, teams, fixtures, now):
    ordered = sorted(fixtures, key=lambda f: f.slot)
    _require(
        len(ordered) == _fixture_count(week, season) and len(teams) == season.count,
        "GRIDIRON_FIXTURE_COUNT",
    )
    used = set()
    seeds = set()
    records = []
    for i, f in enumerate(ordered, 1):
        home, away = f.home_franchise_id, f.away_franchise_id
        _require(
            type(f.week_number) is int
            and type(f.slot) is int
            and (f.week_id, f.season_id, f.week_number, f.phase, f.slot)
            == (week.id, season.id, week.number, week.phase, i)
            and f.id == _natural_id("GFX", season.id, week.number, i)
            and home != away
            and {home, away} <= teams
            and not used.intersection((home, away)),
            "GRIDIRON_FIXTURE_INVALID",
        )
        used.update((home, away))
        if f.phase == "REGULAR":
            _require(f.home_seed is f.away_seed is None, "GRIDIRON_FIXTURE_SEEDS")
        else:
            _require(
                type(f.home_seed) is int
                and type(f.away_seed) is int
                and 1 <= f.home_seed < f.away_seed <= season.playoffs
                and (
                    week.phase != "SEMIFINAL"
                    or (f.home_seed, f.away_seed) == (i, season.playoffs + 1 - i)
                )
                and not seeds.intersection((f.home_seed, f.away_seed)),
                "GRIDIRON_FIXTURE_SEEDS",
            )
            seeds.update((f.home_seed, f.away_seed))
        records.append(
            {
                "FixtureId": f.id,
                "SeasonId": f.season_id,
                "WeekId": f.week_id,
                "Slot": i,
                "Phase": str(f.phase),
                "HomeFranchiseId": home,
                "AwayFranchiseId": away,
                "HomeSeed": f.home_seed,
                "AwaySeed": f.away_seed,
                "CreatedAtUtc": as_utc(now),
            }
        )
    return tuple(ordered), records


class SqlWeeks:
    """Bind the caller's scope before fetching any week, franchise or activity row."""

    def __init__(
        self,
        scope,
        store,
        *,
        fixture_type=None,
        standing_type=None,
        award_type=None,
        phase_type=str,
        standing_check=None,
        award_check=None,
        actor=None,
        request_id=None,
    ):
        _require(scope and len(scope.encode("utf-16-le")) <= 256, "SCOPE_MISMATCH")
        self.scope = scope
        self.store = store
        self.fixture_type = fixture_type
        self.standing_type = standing_type
        self.award_type = award_type
        self.phase_type = phase_type
        self.standing_check = standing_check
        self.award_check = award_check
        self.actor = actor or sha256(b"focus-gridiron").hexdigest()
        self.request_id = request_id
        _require(
            isinstance(self.actor, str)
            and re.fullmatch("[0-9a-f]{64}", self.actor)
            and (request_id is None or _text(request_id, 80)),
            "GRIDIRON_AUDIT_INVALID",
        )
        self._binding = (scope, bytearray(scope.encode("utf-16-le")))

    def _table(self, name):
        return self.store.resolve("gridiron." + name)

    @contextmanager
    def _transaction(self):
        try:
            with self.store.transaction() as cur:
                yield cur
        except SqlError as exc:
            if exc.number == 52047:
                raise GridironVersionConflict(exc.code, exc.number) from None
            typed = map_error(exc)
            if typed is exc:
                raise
            raise typed from None

    def _lock(self, cur, key):
        cur.execute(
            """
            DECLARE @rc int;
            EXEC @rc=sp_getapplock @Resource=%s,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
            IF @rc < 0 THROW 52006,'GRIDIRON_LOCK_UNAVAILABLE',1;
        """,
            (key,),
        )

    def _season(self, cur, season_id, *, lock=False):
        if lock:
            self._lock(cur, "GRIDIRON_SEASON:" + season_id)
        cur.execute(
            f"""
            SELECT s.SeasonId,s.LeagueId,s.RegularWeeks,s.PlayoffFranchises,s.FranchiseCount,
                   s.ClosedAtUtc,l.Mode,p.PlayerCardsEnabled,p.PublicIndividualLeaderboards
            FROM {self._table("Season")} s WITH (HOLDLOCK)
            JOIN {self._table("League")} l ON l.LeagueId=s.LeagueId
            JOIN {self._table("Policy")} p ON p.GridironPolicyId=s.GridironPolicyId
            WHERE s.SeasonId=%s AND l.ScopeKey=%s AND CONVERT(varbinary(256),l.ScopeKey)=%s
        """,
            (season_id, *self._binding),
        )
        row = cur.fetchone()
        _require(row and row[0] == season_id, "GRIDIRON_SEASON_UNKNOWN")
        return _Season(*row[:5], _utc(row[5]), *row[6:])

    def season_closed(self, season_id):
        with self._transaction() as cur:
            return self._season(cur, season_id).closed is not None

    def _weeks(self, cur, *, season_id=None, week_id=None):
        clause = "w.WeekId=%s" if week_id is not None else "w.SeasonId=%s"
        cur.execute(
            f"""
            SELECT w.WeekId,w.SeasonId,w.WeekNumber,w.Phase,w.State,w.Version,w.CurrentRatingRunId,
                   COALESCE(r.Revision,0),w.WeekStartUtc,w.WeekEndUtc,w.EvidenceCutoffUtc,w.IsoWeek
            FROM {self._table("Week")} w WITH (HOLDLOCK)
            JOIN {self._table("Season")} s ON s.SeasonId=w.SeasonId
            JOIN {self._table("League")} l ON l.LeagueId=s.LeagueId
            LEFT JOIN {self._table("RatingRun")} r ON r.WeekId=w.WeekId AND r.RatingRunId=w.CurrentRatingRunId AND r.Outcome='FROZEN'
            WHERE {clause} AND l.ScopeKey=%s AND CONVERT(varbinary(256),l.ScopeKey)=%s ORDER BY w.WeekNumber
        """,
            (week_id if week_id is not None else season_id, *self._binding),
        )
        weeks = tuple(
            WeekHead(*r[:3], self.phase_type(r[3]), *r[4:8], *map(_utc, r[8:11]), r[11])
            for r in cur.fetchall()
        )
        _require(
            all(
                w.id == _natural_id("GWK", w.season_id, w.number)
                and (w.current_rating_run_id is None)
                == (w.revision == 0)
                == (w.state in ("UPCOMING", "OPEN"))
                for w in weeks
            )
        )
        return weeks

    def _week(self, cur, week_id, *, lock=False):
        if lock:
            self._lock(cur, "GRIDIRON_WEEK:" + week_id)
        rows = self._weeks(cur, week_id=week_id)
        _require(len(rows) == 1 and rows[0].id == week_id, "GRIDIRON_WEEK_UNKNOWN", 52019)
        return rows[0]

    def week(self, week_id):
        with self._transaction() as cur:
            return self._week(cur, week_id)

    def weeks(self, season_id, states=None):
        with self._transaction() as cur:
            season = self._season(cur, season_id)
            rows = self._weeks(cur, season_id=season_id)
            _require(
                len(rows) == season.regular + season.playoffs // 2
                and all(w.number == i for i, w in enumerate(rows, 1))
            )
            return tuple(w for w in rows if states is None or w.state in states)

    def closed_week_numbers_after(self, season_id, n):
        return tuple(w.number for w in self.weeks(season_id, ("CLOSED",)) if w.number > n)

    def _transition(
        self, week_id, version, actor, request_id, now, rating_run_id, *, to_state=None, reason=None
    ):
        _require(
            isinstance(actor, str)
            and bool(re.fullmatch("[0-9a-f]{64}", actor))
            and _text(request_id, 80)
            and (rating_run_id is None or _text(rating_run_id, 80)),
            "GRIDIRON_AUDIT_INVALID",
        )
        with self._transaction() as cur:
            week = self._week(cur, week_id, lock=True)
            season = self._season(cur, week.season_id)
            _require(not season.closed, "GRIDIRON_SEASON_CLOSED")
            if type(version) is not int or not 1 <= version < 2**63:
                raise GridironVersionConflict(
                    "GRIDIRON_VERSION_CONFLICT", 52047 if to_state is None else 52020
                )
            if to_state is None:
                proc = self._table("usp_ReviseWeekRatings")
                pair = (rating_run_id, reason)
                _require(_text(reason, 64), "GRIDIRON_REVISION_REASON_REQUIRED", 52029)
                target = "RATING_FROZEN"
            else:
                proc = self._table("usp_AdvanceWeek")
                pair = (str(to_state), rating_run_id)
                target = to_state
                _require(_text(to_state, 16), "GRIDIRON_ILLEGAL_TRANSITION", 52021)
            cur.execute(
                f"""
                DECLARE @v bigint;
                EXEC {proc} %s,%s,%s,%s,%s,%s,%s,@v OUTPUT;
                SELECT @v;
            """,
                (week_id, version, *pair, actor, request_id, _stamp(now)),
            )
            (updated,) = cur.fetchone()
            if to_state == "SIMULATED":
                # The procedure checks all *existing* fixtures. A partial or empty
                # schedule must also fail before the outer transaction commits.
                cur.execute(
                    f"SELECT COUNT(*) FROM {self._table('Fixture')} WHERE SeasonId=%s AND WeekId=%s",
                    (week.season_id, week.id),
                )
                _require(
                    cur.fetchone() == (_fixture_count(week, season),),
                    "GRIDIRON_RESULTS_INCOMPLETE",
                    52025,
                )
            if to_state == "CLOSED":
                # A corrected week still has a full set of standings from
                # the prior revision. Require a rebuild on the new games.
                source = self._source_sha(cur, season, week.number)
                cur.execute(
                    f"""SELECT COUNT(*) FROM {self._table("StandingRow")} WITH (HOLDLOCK)
                        WHERE SeasonId=%s AND ThroughWeekNumber=%s AND SourceSha=%s""",
                    (season.id, week.number, source),
                )
                _require(cur.fetchone() == (season.count,), "GRIDIRON_STANDINGS_MISSING", 52026)
            after = self._week(cur, week_id)
            _require(after.version == updated == week.version + 1 and after.state == target)
            _require(
                after.current_rating_run_id
                == (rating_run_id if target == "RATING_FROZEN" else week.current_rating_run_id)
            )
            return updated

    def advance_week(self, week_id, expected_version, to_state, rating_run_id, actor, request_id, now):
        return self._transition(
            week_id, expected_version, actor, request_id, now, rating_run_id, to_state=to_state
        )

    def revise_week_ratings(
        self, week_id, expected_version, rating_run_id, reason, actor, request_id, now
    ):
        return self._transition(
            week_id, expected_version, actor, request_id, now, rating_run_id, reason=reason
        )

    def _teams(self, cur, season):
        cur.execute(
            f"""SELECT sf.FranchiseId FROM {self._table("SeasonFranchise")} sf
                JOIN {self._table("Franchise")} f ON f.FranchiseId=sf.FranchiseId
                WHERE sf.SeasonId=%s AND f.LeagueId=%s""",
            (season.id, season.league_id),
        )
        teams = {row[0] for row in cur.fetchall()}
        _require(len(teams) == season.count, "GRIDIRON_SEASON_COUNT")
        return teams

    def _fixtures(self, cur, week):
        cur.execute(
            f"""
            SELECT FixtureId,SeasonId,WeekId,Slot,Phase,HomeFranchiseId,AwayFranchiseId,HomeSeed,AwaySeed
            FROM {self._table("Fixture")} WHERE SeasonId=%s AND WeekId=%s ORDER BY Slot
        """,
            (week.season_id, week.id),
        )
        return tuple(
            self.fixture_type(*row[:3], week.number, row[3], self.phase_type(row[4]), *row[5:])
            for row in cur.fetchall()
        )

    def fixtures(self, week_id):
        with self._transaction() as cur:
            return self._fixtures(cur, self._week(cur, week_id))

    def write_fixtures(self, week_id, fixtures, *, now):
        with self._transaction() as cur:
            week = self._week(cur, week_id, lock=True)
            season = self._season(cur, week.season_id)
            expected, rows = _fixture_rows(week, season, self._teams(cur, season), fixtures, now)
            prior = self._fixtures(cur, week)
            if prior:
                _require(prior == expected, "GRIDIRON_IDEMPOTENCY_CONFLICT", 52010)
                return False
            _require(
                not season.closed and week.state in ("UPCOMING", "OPEN", "RATING_FROZEN"),
                "GRIDIRON_FIXTURE_LOCKED",
            )
            bulk_insert(cur, self.store.catalog, "gridiron.Fixture", rows)
            _require(self._fixtures(cur, week) == expected, "GRIDIRON_FIXTURE_READBACK_FAILED")
            return True

    def _audit(self, cur, kind, entity, identity, reason, now):
        key = "GAU-" + sha256(f"{kind}|{identity}".encode("utf-16-le")).hexdigest()
        cur.execute(
            f"""
            INSERT INTO {self._table("Audit")}
                (AuditId,ScopeKey,EventKind,ActorSubjectHash,EntityKind,EntityId,ReasonCode,RequestId,CreatedAtUtc)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
            (key, self.scope, kind, self.actor, entity, identity, reason, self.request_id, _stamp(now)),
        )

    def close_season(self, season_id, now):
        """Never issue a zero-row UPDATE. The immutability trigger rejects one on replay."""
        with self._transaction() as cur:
            season = self._season(cur, season_id, lock=True)
            if season.closed:
                return False
            weeks = self._weeks(cur, season_id=season_id)
            _require(
                len(weeks) == season.regular + season.playoffs // 2
                and all(w.number == i and w.state == "CLOSED" for i, w in enumerate(weeks, 1))
                and weeks[-1].phase == ("FINAL" if season.playoffs else "REGULAR")
                and as_utc(now) >= weeks[-1].cutoff_utc,
                "GRIDIRON_SEASON_INCOMPLETE",
            )
            cur.execute(
                f"""
                UPDATE {self._table("Season")} SET ClosedAtUtc=%s WHERE SeasonId=%s AND ClosedAtUtc IS NULL
            """,
                (_stamp(now), season_id),
            )
            _require(
                self._season(cur, season_id).closed == as_utc(now), "GRIDIRON_SEASON_READBACK_FAILED"
            )
            self._audit(cur, "SEASON_CLOSED", "Season", season_id, "LAST_WEEK_CLOSED", now)
            return True

    def _read_run(self, cur, week_id, key):
        _require(_text(key, 128), "GRIDIRON_WEEK_LEASE_INVALID")
        cur.execute(
            f"""
            SELECT WeekRunId,WeekId,IdempotencyKey,TriggerKind,Status,LeaseOwner,LeaseUntilUtc,
                   Attempts,Version,ResultReceipt,ErrorCode,ResultSha,FinishedAtUtc
            FROM {self._table("WeekRun")} WHERE WeekId=%s AND IdempotencyKey=%s
        """,
            (week_id, key),
        )
        row = cur.fetchone()
        if not row:
            return None
        _require(
            row[:3] == (_natural_id("GWR", week_id, key), week_id, key),
            "GRIDIRON_IDEMPOTENCY_CONFLICT",
            52010,
        )
        raw, code, sha, finished = row[9:]
        receipt = None
        if raw is not None:
            raw = bytes(raw)
            _require(sha256(raw).hexdigest() == sha, "GRIDIRON_WEEK_RECEIPT_INVALID")
            try:
                receipt = strict_loads(raw)
            except CodecError:
                raise SqlError("GRIDIRON_WEEK_RECEIPT_INVALID") from None
            _require(
                isinstance(receipt, dict) and canonical_bytes(receipt) == raw,
                "GRIDIRON_WEEK_RECEIPT_INVALID",
            )
        terminal = row[4] in ("completed", "not_due", "failed")
        _require(
            (terminal or row[4] in ("queued", "running"))
            and terminal == (finished is not None)
            and (raw is None) == (sha is None)
            and (terminal or (raw is None and code is None))
            and (row[4] != "failed" or _text(code, 64))
            and (row[4] == "running") == (row[5] is not None) == (row[6] is not None)
            and (row[4] not in ("completed", "not_due") or raw is not None),
            "GRIDIRON_WEEK_RECEIPT_INVALID",
        )
        return WeekRun(*row[:6], _utc(row[6]), *row[7:9], receipt, code)

    def week_run(self, week_id, key):
        with self._transaction() as cur:
            self._week(cur, week_id)
            return self._read_run(cur, week_id, key)

    def claim_week_run(self, week_id, key, trigger_kind, owner, lease_seconds, *, now, max_attempts):
        with self._transaction() as cur:
            self._week(cur, week_id, lock=True)
            existing = self._read_run(cur, week_id, key)
            run = claim(
                existing,
                week_id,
                key,
                trigger_kind,
                owner,
                lease_seconds,
                now=now,
                max_attempts=max_attempts,
            )
            if run is existing:
                return run
            table = self._table("WeekRun")
            values = (owner, _stamp(run.lease_until), run.attempts, run.version)
            if existing:
                cur.execute(
                    f"""
                    UPDATE {table}
                    SET LeaseOwner=%s,LeaseUntilUtc=%s,Attempts=%s,Version=%s,Status='running',
                        ResultSha=NULL,ResultReceipt=NULL,ErrorCode=NULL,FinishedAtUtc=NULL
                    WHERE WeekRunId=%s AND Version=%s
                """,
                    (*values, run.id, existing.version),
                )
            else:
                cur.execute(
                    f"""
                    INSERT INTO {table}
                        (WeekRunId,WeekId,IdempotencyKey,TriggerKind,Status,LeaseOwner,LeaseUntilUtc,Attempts,Version,CreatedAtUtc)
                    VALUES (%s,%s,%s,%s,'running',%s,%s,%s,%s,%s)
                """,
                    (run.id, week_id, key, trigger_kind, *values, _stamp(now)),
                )
            _require(self._read_run(cur, week_id, key) == run, "GRIDIRON_WEEK_LEASE_LOST")
            return run

    def finish_week_run(self, run, status, receipt, *, now, error_code=None):
        with self._transaction() as cur:
            self._week(cur, run.week_id, lock=True)
            previous = self._read_run(cur, run.week_id, run.key)
            final = finish(previous, run, status, receipt, now=now, error_code=error_code)
            raw = canonical_bytes(final.receipt)
            cur.execute(
                f"""
                UPDATE {self._table("WeekRun")}
                SET Status=%s,LeaseOwner=NULL,LeaseUntilUtc=NULL,Version=%s,ResultSha=%s,ResultReceipt=%s,ErrorCode=%s,FinishedAtUtc=%s
                WHERE WeekRunId=%s AND Version=%s AND LeaseOwner=%s AND LeaseUntilUtc>%s AND Status='running'
            """,
                (
                    status,
                    final.version,
                    sha256(raw).hexdigest(),
                    bytearray(raw),
                    error_code,
                    _stamp(now),
                    run.id,
                    run.version,
                    run.owner,
                    _stamp(now),
                ),
            )
            _require(self._read_run(cur, run.week_id, run.key) == final, "GRIDIRON_WEEK_LEASE_LOST")
            return final

    def _standings(self, cur, season_id, through_week):
        cur.execute(
            f"""
            SELECT SeasonId,ThroughWeekNumber,FranchiseId,Played,Wins,Losses,Ties,NotPlayed,
                   PointsFor,PointsAgainst,LeaguePoints,WinPct,StandingRank,PlayoffSeed,SourceSha
            FROM {self._table("StandingRow")} WHERE SeasonId=%s AND ThroughWeekNumber=%s ORDER BY StandingRank
        """,
            (season_id, through_week),
        )
        return tuple(self.standing_type(*row) for row in cur.fetchall())

    def standings(self, season_id, through_week):
        with self._transaction() as cur:
            self._season(cur, season_id)
            rows = self._standings(cur, season_id, through_week)
            if rows and self.standing_check:
                self.standing_check(rows, season_id, through_week)
            return rows

    def _source_sha(self, cur, season, through_week):
        cur.execute(
            f"""
            SELECT g.GameResultId,g.Revision
            FROM {self._table("vCurrentGameResult")} g WITH (HOLDLOCK)
            JOIN {self._table("Week")} w WITH (HOLDLOCK) ON g.WeekId=w.WeekId AND g.SeasonId=w.SeasonId
                AND g.RatingRunId=w.CurrentRatingRunId
            WHERE g.SeasonId=%s AND g.Phase='REGULAR' AND w.WeekNumber<=%s
        """,
            (season.id, through_week),
        )
        games = sorted(cur.fetchall())
        _require(
            len(games) == (season.count // 2) * min(through_week, season.regular),
            "GRIDIRON_RESULTS_INCOMPLETE",
            52025,
        )
        return sha256(canonical_bytes(games)).hexdigest()

    def rebuild_standings(self, season_id, through_week, rows, *, now):
        """A single rank permutation. Never delete a projection or rebuild from a stale result set."""
        ordered = tuple(sorted(rows, key=lambda r: r.standing_rank))
        if self.standing_check:
            self.standing_check(ordered, season_id, through_week)
        with self._transaction() as cur:
            season = self._season(cur, season_id, lock=True)
            _require(
                type(through_week) is int
                and 1 <= through_week <= season.regular + season.playoffs // 2
                and len(ordered) == season.count
                and {r.franchise_id for r in ordered} == self._teams(cur, season),
                "GRIDIRON_STANDINGS_INVALID",
            )
            source = self._source_sha(cur, season, through_week)
            _require(
                all(
                    (r.season_id, r.through_week_number, r.standing_rank, r.source_sha)
                    == (season_id, through_week, rank, source)
                    for rank, r in enumerate(ordered, 1)
                ),
                "GRIDIRON_STANDINGS_SOURCE_MISMATCH",
            )
            if self._standings(cur, season_id, through_week) == ordered:
                return False
            _require(not season.closed, "GRIDIRON_SEASON_CLOSED")
            payload = [
                (
                    r.franchise_id,
                    r.played,
                    r.wins,
                    r.losses,
                    r.ties,
                    r.not_played,
                    r.points_for,
                    r.points_against,
                    r.league_points,
                    r.win_pct,
                    r.standing_rank,
                    r.playoff_seed,
                )
                for r in ordered
            ]
            cur.execute(
                f"""
                MERGE INTO {self._table("StandingRow")} WITH (HOLDLOCK) AS target
                USING (
                    SELECT CAST(%s AS varchar(80)) AS SeasonId,CAST(%s AS tinyint) AS ThroughWeekNumber,
                        CAST(%s AS char(64)) AS SourceSha,CAST(%s AS datetime2(6)) AS BuiltAtUtc, j.*
                    FROM OPENJSON(%s) WITH (
                        FranchiseId varchar(80) '$[0]',Played smallint '$[1]',Wins smallint '$[2]',
                        Losses smallint '$[3]',Ties smallint '$[4]',NotPlayed smallint '$[5]',
                        PointsFor int '$[6]',PointsAgainst int '$[7]',LeaguePoints smallint '$[8]',
                        WinPct decimal(5,3) '$[9]',StandingRank smallint '$[10]',PlayoffSeed tinyint '$[11]'
                    ) AS j
                ) AS src
                ON target.SeasonId=src.SeasonId AND target.ThroughWeekNumber=src.ThroughWeekNumber
                   AND target.FranchiseId=src.FranchiseId
                WHEN MATCHED THEN UPDATE SET
                    Played=src.Played,Wins=src.Wins,Losses=src.Losses,Ties=src.Ties,NotPlayed=src.NotPlayed,
                    PointsFor=src.PointsFor,PointsAgainst=src.PointsAgainst,LeaguePoints=src.LeaguePoints,
                    WinPct=src.WinPct,StandingRank=src.StandingRank,PlayoffSeed=src.PlayoffSeed,
                    SourceSha=src.SourceSha,BuiltAtUtc=src.BuiltAtUtc
                WHEN NOT MATCHED THEN INSERT
                    (SeasonId,ThroughWeekNumber,FranchiseId,Played,Wins,Losses,Ties,NotPlayed,PointsFor,PointsAgainst,
                     LeaguePoints,WinPct,StandingRank,PlayoffSeed,SourceSha,BuiltAtUtc)
                VALUES (src.SeasonId,src.ThroughWeekNumber,src.FranchiseId,src.Played,src.Wins,src.Losses,
                        src.Ties,src.NotPlayed,src.PointsFor,src.PointsAgainst,src.LeaguePoints,src.WinPct,
                        src.StandingRank,src.PlayoffSeed,src.SourceSha,src.BuiltAtUtc);
            """,
                (season_id, through_week, source, _stamp(now), canonical_bytes(payload).decode()),
            )
            _require(
                self._standings(cur, season_id, through_week) == ordered,
                "GRIDIRON_STANDINGS_READBACK_FAILED",
            )
            return True

    def _awards(self, cur, season_id):
        cur.execute(
            f"""
            SELECT AwardId,DedupeKey,SeasonId,WeekId,AwardCode,SubjectKind,FranchiseId,PlayerId,
                   Revision,Revoked,SupersedesAwardId,EvidenceSha,Detail
            FROM {self._table("Award")} WHERE SeasonId=%s ORDER BY AwardedAtUtc,Revision,AwardId
        """,
            (season_id,),
        )
        return tuple(self.award_type(*row) for row in cur.fetchall())

    def awards(self, season_id):
        with self._transaction() as cur:
            self._season(cur, season_id)
            result = self._awards(cur, season_id)
            if self.award_check:
                self.award_check(result, season_id)
            return result

    def append_awards(self, awards, *, now):
        awards = tuple(awards)
        if not awards:
            return 0
        season_id = awards[0].season_id
        with self._transaction() as cur:
            season = self._season(cur, season_id, lock=True)
            teams = self._teams(cur, season)
            windows = {w.id: w for w in self._weeks(cur, season_id=season_id)}
            stored = {a.id: a for a in self._awards(cur, season_id)}
            records = []
            for a in awards:
                _require(a.season_id == season_id, "GRIDIRON_AWARD_SCOPE")
                if a.id in stored:
                    _require(stored[a.id] == a, "GRIDIRON_IDEMPOTENCY_CONFLICT", 52010)
                    continue
                _require(not season.closed, "GRIDIRON_SEASON_CLOSED")
                if a.week_id is not None:
                    _require(
                        a.week_id in windows and windows[a.week_id].phase == "REGULAR",
                        "GRIDIRON_AWARD_SCOPE",
                    )
                if a.player_id is not None:
                    _require(
                        season.mode == "FIXTURE" and season.leaderboard and season.cards,
                        "GRIDIRON_INDIVIDUAL_DISABLED",
                    )
                    cur.execute(
                        f"""
                        SELECT p.PlayerId FROM {self._table("Player")} p
                        WHERE p.LeagueId=%s AND p.PlayerId=%s AND p.PlayerKind='SYNTHETIC_PERSON'
                        AND EXISTS (SELECT 1 FROM {self._table("RosterEntry")} r
                            WHERE r.SeasonId=%s AND r.PlayerId=p.PlayerId)
                    """,
                        (season.league_id, a.player_id, season_id),
                    )
                    _require(cur.fetchone() == (a.player_id,), "GRIDIRON_AWARD_SCOPE")
                else:
                    _require(a.franchise_id in teams, "GRIDIRON_AWARD_SCOPE")
                _require(
                    a.id == _natural_id("GAW", a.dedupe_key)
                    and (a.supersedes_award_id is None or a.supersedes_award_id in stored),
                    "GRIDIRON_AWARD_INVALID",
                )
                records.append(
                    {
                        "AwardId": a.id,
                        "DedupeKey": a.dedupe_key,
                        "SeasonId": a.season_id,
                        "WeekId": a.week_id,
                        "AwardCode": a.award_code,
                        "SubjectKind": a.subject_kind,
                        "FranchiseId": a.franchise_id,
                        "PlayerId": a.player_id,
                        "Revision": a.revision,
                        "Revoked": a.revoked,
                        "SupersedesAwardId": a.supersedes_award_id,
                        "EvidenceSha": a.evidence_sha,
                        "Detail": a.detail,
                        "AwardedAtUtc": as_utc(now),
                    }
                )
                stored[a.id] = a
            if not records:
                return 0
            _require(self.award_check is not None, "GRIDIRON_AWARD_VALIDATOR_REQUIRED")
            self.award_check(tuple(stored.values()), season_id)
            bulk_insert(cur, self.store.catalog, "gridiron.Award", records)
            for record in records:
                event = "AWARD_REVOKED" if record["Revoked"] else "AWARD_GRANTED"
                self._audit(cur, event, "Award", record["AwardId"], record["AwardCode"], now)
            _require(
                {a.id: a for a in self._awards(cur, season_id)} == stored,
                "GRIDIRON_AWARD_READBACK_FAILED",
            )
            return len(records)
