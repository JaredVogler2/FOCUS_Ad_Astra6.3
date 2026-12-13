"""Scoped synthetic league state. Each mutation commits one checked fixture revision."""

from __future__ import annotations

import gzip
import re
from base64 import b64decode, b64encode
from collections import Counter
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from hashlib import sha256

from focus.codec import canonical_bytes, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.gridiron_games import _CHILDREN, _HEADER, GameInvariantError, _box, _identity, _verify
from focus.data.gridiron_setup import GridironIdempotencyConflict, GridironVersionConflict
from focus.data.gridiron_weeks import (
    WeekHead,
    WeekRun,
    _fixture_count,
    _fixture_rows,
    _natural_id,
    _require,
    _Season,
    _text,
    claim,
    finish,
)
from focus.data.payloads import decode_gzip
from focus.data.sql import SqlError
from focus.timebase import as_utc

# Individual child groups are bounded independently of the size of a season.
_MAX_GROUP = 16 << 20


def pack(data: bytes):
    _require(type(data) is bytes and len(data) <= _MAX_GROUP, "GRIDIRON_GROUP_INVALID")
    return {
        "gzip": b64encode(gzip.compress(data, compresslevel=3, mtime=0)).decode("ascii"),
        "sha": sha256(data).hexdigest(),
        "bytes": len(data),
    }


def unpack(row):
    try:
        n = row["bytes"]
        _require(
            type(n) is int and 0 <= n <= _MAX_GROUP and len(row["gzip"]) <= 2 * _MAX_GROUP,
            "GRIDIRON_GROUP_INVALID",
        )
        raw = b64decode(row["gzip"], validate=True)
        _require(b64encode(raw).decode("ascii") == row["gzip"], "GRIDIRON_GROUP_INVALID")
        data = decode_gzip(raw, row["sha"], max_bytes=n)
        _require(len(data) == n, "GRIDIRON_GROUP_INVALID")
        return data
    except (ValueError, KeyError, TypeError):
        raise SqlError("GRIDIRON_GROUP_INVALID") from None


def _plain(value):
    return strict_loads(canonical_bytes(value))


def _instant(text):
    return as_utc(datetime.fromisoformat(text)) if text is not None else None


def season_from_state(state, season_id, scope):
    season = state.get("Season", {}).get(season_id)
    _require(season, "GRIDIRON_SEASON_UNKNOWN")
    lid = season["league_id"]
    league = state["League"].get(lid)
    _require(
        league
        and league["scope"] == scope
        and league["mode"] == "FIXTURE"
        and lid == _natural_id("GLG", scope, league["code"])
        and season_id == _natural_id("GSN", lid, season["code"])
        and season["policy_id"] in state["policies"],
        "GRIDIRON_SEASON_UNKNOWN",
    )
    # Only the demonstration policy can be persisted by the fixture setup.
    # Personal cards in a live league and individual awards are both disabled.
    return _Season(
        season_id,
        lid,
        season["regular_weeks"],
        season["playoff_franchises"],
        season["franchise_count"],
        _instant(season.get("closed_at_utc")),
        league["mode"],
        False,
        False,
    )


def _head(state, row, phase_type):
    current = row["current_rating_run_id"]
    revision = 0
    if current:
        run = state["RatingRun"][current]
        _require(run["id"] == current and run["week_id"] == row["id"] and run["outcome"] == "FROZEN")
        revision = run["revision"]
    _require(
        row["id"] == _natural_id("GWK", row["season_id"], row["number"])
        and row["state"] in {"UPCOMING", "OPEN", "RATING_FROZEN", "SIMULATED", "CLOSED"}
        and type(row["version"]) is int
        and row["version"] > 0
        and type(revision) is int
        and revision >= 0
        and (current is None) == (revision == 0)
        and (current is None) == (row["state"] in {"UPCOMING", "OPEN"})
    )
    return WeekHead(
        row["id"],
        row["season_id"],
        row["number"],
        phase_type(row["phase"]),
        row["state"],
        row["version"],
        current,
        revision,
        _instant(row["start_utc"]),
        _instant(row["end_utc"]),
        _instant(row["cutoff_utc"]),
        row["iso_week"],
    )


def week_from_state(state, week_id, scope, phase_type=str):
    row = state.get("Week", {}).get(week_id)
    _require(row and row["id"] == week_id, "GRIDIRON_WEEK_UNKNOWN", 52019)
    season_from_state(state, row["season_id"], scope)
    return _head(state, row, phase_type)


def _audit(state, scope, kind, subject, identity, reason, now, actor, request_id, version=None):
    suffix = "" if version is None else "|" + str(version)
    key = "GAU-" + sha256(f"{kind}|{identity}{suffix}".encode("utf-16-le")).hexdigest()
    log = state.setdefault("Audit", {})
    _require(key not in log, "GRIDIRON_AUDIT_INVALID")
    log[key] = {
        "scope_key": scope,
        "event_kind": kind,
        "entity_kind": subject,
        "entity_id": identity,
        "reason_code": reason,
        "created_at_utc": as_utc(now).isoformat(),
        "actor_subject_hash": actor,
        "request_id": request_id,
    }


def _same(ok):
    if not ok:
        raise GridironIdempotencyConflict("GRIDIRON_IDEMPOTENCY_CONFLICT", 52010)


def _latest(state, fixture_id):
    return max(
        (r for r in state.get("GameResult", {}).values() if r["fixture_id"] == fixture_id),
        key=lambda r: r["revision"],
        default=None,
    )


def _spec(row, constructor, phase_type):
    return constructor(**(row | {"phase": phase_type(row["phase"])}))


class _Scoped:
    def __init__(self, scope, store):
        _require(
            type(scope) is str and scope and len(scope.encode("utf-16-le")) <= 256, "SCOPE_MISMATCH"
        )
        _require(isinstance(store, FixtureStore), "REPOSITORY_UNAVAILABLE")
        self.scope = scope
        self.store = store
        self.slot = "gridiron:" + scope

    @contextmanager
    def _transaction(self, scope, *, write=False):
        _require(scope == self.scope, "SCOPE_MISMATCH")
        try:
            with (
                self.store.transaction(self.slot)
                if write
                else nullcontext(self.store.get(self.slot)) as state
            ):
                yield state
        except (ValueError, TypeError, KeyError, ArithmeticError, AssertionError, AttributeError):
            if isinstance(self, FixtureGames):
                raise GameInvariantError() from None
            raise SqlError("GRIDIRON_WEEK_READBACK_FAILED") from None


class FixtureWeeks(_Scoped):
    """All heads, fixture definitions, leases and projections share a scoped transaction."""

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
        super().__init__(scope, store)
        self.fixture_type = fixture_type
        self.standing_type = standing_type
        self.award_type = award_type
        self.phase_type = phase_type
        self.standing_check = standing_check
        self.award_check = award_check
        self.actor = actor or sha256(b"focus-gridiron").hexdigest()
        self.request_id = request_id

    def season_closed(self, season_id):
        with self._transaction(self.scope) as state:
            return season_from_state(state, season_id, self.scope).closed is not None

    def _week(self, state, week_id):
        return week_from_state(state, week_id, self.scope, self.phase_type)

    def week(self, week_id):
        with self._transaction(self.scope) as state:
            return self._week(state, week_id)

    def _weeks(self, state, season_id):
        season = season_from_state(state, season_id, self.scope)
        rows = sorted(
            (
                _head(state, r, self.phase_type)
                for r in state["Week"].values()
                if r["season_id"] == season_id
            ),
            key=lambda w: w.number,
        )
        _require(
            len(rows) == season.regular + season.playoffs // 2
            and all(i == w.number for i, w in enumerate(rows, 1))
        )
        return rows

    def weeks(self, season_id, states=None):
        with self._transaction(self.scope) as state:
            return tuple(
                w for w in self._weeks(state, season_id) if states is None or w.state in states
            )

    def closed_week_numbers_after(self, season_id, n):
        return tuple(w.number for w in self.weeks(season_id, ("CLOSED",)) if w.number > n)

    def close_season(self, season_id, now):
        with self._transaction(self.scope, write=True) as state:
            season = season_from_state(state, season_id, self.scope)
            if season.closed:
                return False
            weeks = self._weeks(state, season_id)
            _require(
                all(w.state == "CLOSED" for w in weeks)
                and weeks[-1].phase == ("FINAL" if season.playoffs else "REGULAR")
                and as_utc(now) >= weeks[-1].cutoff_utc,
                "GRIDIRON_SEASON_INCOMPLETE",
            )
            state["Season"][season_id]["closed_at_utc"] = as_utc(now).isoformat()
            _audit(
                state,
                self.scope,
                "SEASON_CLOSED",
                "Season",
                season_id,
                "LAST_WEEK_CLOSED",
                now,
                self.actor,
                self.request_id,
            )
            return True

    @staticmethod
    def _teams(state, season):
        teams = {
            r["franchise_id"]
            for r in state.get("SeasonFranchise", {}).values()
            if r["season_id"] == season.id
        }
        _require(
            len(teams) == season.count
            and all(state["Franchise"][f]["league_id"] == season.league_id for f in teams),
            "GRIDIRON_SEASON_COUNT",
        )
        return teams

    def _fixtures(self, state, week):
        items = (
            _spec(row, self.fixture_type, self.phase_type)
            for row in state.get("Fixture", {}).values()
            if row["season_id"] == week.season_id and row["week_id"] == week.id
        )
        return tuple(sorted(items, key=lambda x: x.slot))

    def fixtures(self, week_id):
        with self._transaction(self.scope) as state:
            return self._fixtures(state, self._week(state, week_id))

    def write_fixtures(self, week_id, fixtures, *, now):
        with self._transaction(self.scope, write=True) as state:
            week = self._week(state, week_id)
            season = season_from_state(state, week.season_id, self.scope)
            ordered, _ = _fixture_rows(week, season, self._teams(state, season), fixtures, now)
            prior = self._fixtures(state, week)
            if prior:
                _same(prior == ordered)
                return False
            _require(
                not season.closed and week.state in ("UPCOMING", "OPEN", "RATING_FROZEN"),
                "GRIDIRON_FIXTURE_LOCKED",
            )
            table = state.setdefault("Fixture", {})
            for item in ordered:
                _same(item.id not in table)
                table[item.id] = _plain(item)
            _require(self._fixtures(state, week) == ordered, "GRIDIRON_FIXTURE_READBACK_FAILED")
            return True

    def _read_run(self, state, week_id, key):
        _require(_text(key, 128), "GRIDIRON_WEEK_LEASE_INVALID")
        ident = _natural_id("GWR", week_id, key)
        row = state.get("WeekRun", {}).get(ident)
        if row is None:
            return None
        run = WeekRun(**(row["run"] | {"lease_until": _instant(row["run"]["lease_until"])}))
        _same((run.id, run.week_id, run.key) == (ident, week_id, key))
        digest = sha256(canonical_bytes(run.receipt)).hexdigest() if run.receipt is not None else None
        terminal = run.status in ("completed", "failed", "not_due")
        _require(
            row["result_sha"] == digest
            and (terminal or run.status in ("queued", "running"))
            and terminal == (row["finished_at_utc"] is not None)
            and (terminal or (run.receipt is None and run.error_code is None))
            and (run.status != "failed" or _text(run.error_code, 64))
            and (run.status == "running") == (run.owner is not None) == (run.lease_until is not None)
            and (run.status not in ("completed", "not_due") or run.receipt is not None)
            and (run.receipt is None or isinstance(run.receipt, dict)),
            "GRIDIRON_WEEK_RECEIPT_INVALID",
        )
        return run

    def week_run(self, week_id, key):
        with self._transaction(self.scope) as state:
            self._week(state, week_id)
            return self._read_run(state, week_id, key)

    def claim_week_run(self, week_id, key, trigger_kind, owner, lease_seconds, *, now, max_attempts):
        with self._transaction(self.scope, write=True) as state:
            self._week(state, week_id)
            existing = self._read_run(state, week_id, key)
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
            row = state.setdefault("WeekRun", {}).setdefault(
                run.id, {"created_at_utc": as_utc(now).isoformat()}
            )
            row.update(run=_plain(run), finished_at_utc=None, result_sha=None)
            _require(self._read_run(state, week_id, key) == run, "GRIDIRON_WEEK_LEASE_LOST")
            return run

    def finish_week_run(self, run, status, receipt, *, now, error_code=None):
        with self._transaction(self.scope, write=True) as state:
            self._week(state, run.week_id)
            previous = self._read_run(state, run.week_id, run.key)
            final = finish(previous, run, status, receipt, now=now, error_code=error_code)
            state["WeekRun"][run.id].update(
                run=_plain(final),
                result_sha=sha256(canonical_bytes(final.receipt)).hexdigest(),
                finished_at_utc=as_utc(now).isoformat(),
            )
            _require(self._read_run(state, run.week_id, run.key) == final, "GRIDIRON_WEEK_LEASE_LOST")
            return final

    def advance_week(self, week_id, expected_version, to_state, rating_run_id, actor, request_id, now):
        return self._change(week_id, expected_version, to_state, rating_run_id, actor, request_id, now)

    def revise_week_ratings(
        self, week_id, expected_version, rating_run_id, reason, actor, request_id, now
    ):
        _require(_text(reason, 64), "GRIDIRON_REVISION_REASON_REQUIRED", 52029)
        return self._change(
            week_id, expected_version, "RATING_FROZEN", rating_run_id, actor, request_id, now, reason
        )

    def _change(
        self, week_id, expected_version, to_state, rating_run_id, actor, request_id, now, reason=None
    ):
        _require(
            isinstance(actor, str)
            and re.fullmatch("[0-9a-f]{64}", actor)
            and _text(request_id, 80)
            and (rating_run_id is None or _text(rating_run_id, 80)),
            "GRIDIRON_AUDIT_INVALID",
        )
        now = as_utc(now)
        with self._transaction(self.scope, write=True) as state:
            week = self._week(state, week_id)
            season = season_from_state(state, week.season_id, self.scope)
            _require(not season.closed, "GRIDIRON_SEASON_CLOSED")
            if type(expected_version) is not int or week.version != expected_version:
                raise GridironVersionConflict("GRIDIRON_VERSION_CONFLICT", 52047 if reason else 52020)
            if reason:
                _require(
                    week.state in ("RATING_FROZEN", "SIMULATED", "CLOSED"),
                    "GRIDIRON_REVISION_TOO_EARLY",
                    52027,
                )
            else:
                allowed = {
                    "UPCOMING": "OPEN",
                    "OPEN": "RATING_FROZEN",
                    "RATING_FROZEN": "SIMULATED",
                    "SIMULATED": "CLOSED",
                }
                _require(
                    _text(to_state, 16) and allowed.get(week.state) == to_state,
                    "GRIDIRON_ILLEGAL_TRANSITION",
                    52021,
                )
            if to_state == "OPEN":
                _require(now >= week.start_utc, "GRIDIRON_WEEK_NOT_STARTED", 52022)
            elif to_state == "RATING_FROZEN":
                _require(now >= week.cutoff_utc, "GRIDIRON_EVIDENCE_CUTOFF_NOT_REACHED", 52023)
                run = state.get("RatingRun", {}).get(rating_run_id)
                valid = run and run["week_id"] == week_id and run["outcome"] == "FROZEN"
                if reason:
                    _require(
                        valid
                        and run["supersedes"] == week.current_rating_run_id
                        and run["revision"] == week.revision + 1,
                        "GRIDIRON_REVISION_INVALID",
                        52028,
                    )
                else:
                    _require(valid, "GRIDIRON_RATING_RUN_INVALID", 52024)
                state["Week"][week_id]["current_rating_run_id"] = rating_run_id
            elif to_state == "SIMULATED":
                games = tuple(
                    row
                    for row in state.get("Fixture", {}).values()
                    if row["week_id"] == week.id and row["season_id"] == season.id
                )
                _require(
                    len(games) == _fixture_count(week, season)
                    and all(
                        (result := _latest(state, f["id"]))
                        and result["rating_run_id"] == week.current_rating_run_id
                        for f in games
                    ),
                    "GRIDIRON_RESULTS_INCOMPLETE",
                    52025,
                )
            elif to_state == "CLOSED":
                rows = state.get("StandingRow", {}).get(f"{season.id}:{week.number}", [])
                _require(
                    {r["franchise_id"] for r in rows} == self._teams(state, season)
                    and {r["source_sha"] for r in rows}
                    == {self._source_sha(state, season, week.number)},
                    "GRIDIRON_STANDINGS_MISSING",
                    52026,
                )
            version = week.version + 1
            state["Week"][week_id].update(
                state=str(to_state), version=version, updated_at_utc=now.isoformat()
            )
            _audit(
                state,
                self.scope,
                "RATINGS_REVISED" if reason else "WEEK_ADVANCED",
                "Week",
                week_id,
                reason or f"{week.state}->{to_state}",
                now,
                actor,
                request_id,
                version,
            )
            _require(self._week(state, week_id).version == version)
            return version

    def _standings(self, state, season_id, through_week):
        rows = state.get("StandingRow", {}).get(f"{season_id}:{through_week}", [])
        return tuple(
            self.standing_type(
                **(row | {"win_pct": Decimal(row["win_pct"]) if row["win_pct"] is not None else None})
            )
            for row in rows
        )

    def standings(self, season_id, through_week):
        with self._transaction(self.scope) as state:
            season_from_state(state, season_id, self.scope)
            rows = self._standings(state, season_id, through_week)
            if rows and self.standing_check:
                self.standing_check(rows, season_id, through_week)
            return rows

    def _source_sha(self, state, season, through_week):
        games = sorted(
            (g["id"], g["revision"])
            for f in state.get("Fixture", {}).values()
            if f["season_id"] == season.id
            and f["phase"] == "REGULAR"
            and f["week_number"] <= through_week
            and (g := _latest(state, f["id"]))
            and g["rating_run_id"] == self._week(state, f["week_id"]).current_rating_run_id
        )
        _require(
            len(games) == (season.count // 2) * min(through_week, season.regular),
            "GRIDIRON_RESULTS_INCOMPLETE",
            52025,
        )
        return sha256(canonical_bytes(games)).hexdigest()

    def rebuild_standings(self, season_id, through_week, rows, *, now):
        ordered = tuple(sorted(rows, key=lambda row: row.standing_rank))
        if self.standing_check:
            self.standing_check(ordered, season_id, through_week)
        with self._transaction(self.scope, write=True) as state:
            season = season_from_state(state, season_id, self.scope)
            _require(
                type(through_week) is int
                and 1 <= through_week <= season.regular + season.playoffs // 2
                and len(ordered) == season.count
                and {r.franchise_id for r in ordered} == self._teams(state, season),
                "GRIDIRON_STANDINGS_INVALID",
            )
            digest = self._source_sha(state, season, through_week)
            _require(
                all(
                    (r.season_id, r.through_week_number, r.standing_rank, r.source_sha)
                    == (season_id, through_week, rank, digest)
                    for rank, r in enumerate(ordered, 1)
                ),
                "GRIDIRON_STANDINGS_SOURCE_MISMATCH",
            )
            if self._standings(state, season_id, through_week) == ordered:
                return False
            _require(not season.closed, "GRIDIRON_SEASON_CLOSED")
            key = f"{season_id}:{through_week}"
            state.setdefault("StandingRow", {})[key] = _plain(ordered)
            state.setdefault("StandingBuiltAtUtc", {})[key] = as_utc(now).isoformat()
            _require(
                self._standings(state, season_id, through_week) == ordered,
                "GRIDIRON_STANDINGS_READBACK_FAILED",
            )
            return True

    def _awards(self, state, season_id):
        rows = (
            row for row in state.get("Award", {}).values() if row["award"]["season_id"] == season_id
        )
        return tuple(
            self.award_type(**row["award"])
            for row in sorted(
                rows, key=lambda r: (_instant(r["at"]), r["award"]["revision"], r["award"]["id"])
            )
        )

    def awards(self, season_id):
        with self._transaction(self.scope) as state:
            season_from_state(state, season_id, self.scope)
            awards = self._awards(state, season_id)
            if self.award_check:
                self.award_check(awards, season_id)
            return awards

    def append_awards(self, awards, *, now):
        awards = tuple(awards)
        if not awards:
            return 0
        season_id = awards[0].season_id
        with self._transaction(self.scope, write=True) as state:
            season = season_from_state(state, season_id, self.scope)
            teams = self._teams(state, season)
            windows = {w.id: w for w in self._weeks(state, season_id)}
            stored = {a.id: a for a in self._awards(state, season_id)}
            inserted = 0
            for item in awards:
                _require(item.season_id == season_id, "GRIDIRON_AWARD_SCOPE")
                if item.id in stored:
                    _same(stored[item.id] == item)
                    continue
                _require(not season.closed, "GRIDIRON_SEASON_CLOSED")
                _require(
                    item.week_id is None
                    or (item.week_id in windows and windows[item.week_id].phase == "REGULAR"),
                    "GRIDIRON_AWARD_SCOPE",
                )
                _require(item.player_id is None, "GRIDIRON_INDIVIDUAL_DISABLED")
                _require(item.franchise_id in teams, "GRIDIRON_AWARD_SCOPE")
                _require(
                    item.id == _natural_id("GAW", item.dedupe_key)
                    and (item.supersedes_award_id is None or item.supersedes_award_id in stored)
                    and item.id not in state.get("Award", {}),
                    "GRIDIRON_AWARD_INVALID",
                )
                state.setdefault("Award", {})[item.id] = {
                    "award": _plain(item),
                    "at": as_utc(now).isoformat(),
                }
                stored[item.id] = item
                inserted += 1
                _audit(
                    state,
                    self.scope,
                    "AWARD_REVOKED" if item.revoked else "AWARD_GRANTED",
                    "Award",
                    item.id,
                    item.award_code,
                    now,
                    self.actor,
                    self.request_id,
                )
            if inserted:
                _require(self.award_check is not None, "GRIDIRON_AWARD_VALIDATOR_REQUIRED")
                self.award_check(tuple(stored.values()), season_id)
                _require(
                    {a.id: a for a in self._awards(state, season_id)} == stored,
                    "GRIDIRON_AWARD_READBACK_FAILED",
                )
            return inserted


def _check(ok, number=None):
    if not ok:
        raise GameInvariantError(number)


def _group(state, table, result_id, kind):
    child = state.get(table, {}).get(result_id)
    if child is None:
        return ()
    _check(child["game_result_id"] == result_id)
    raw = unpack(child["payload"])
    rows = strict_loads(raw)
    _check(type(rows) is list and len(rows) == child["count"] and rows and canonical_bytes(rows) == raw)
    if table == "LineupSlot":
        for row in rows:
            if row["fit"] is not None:
                row["fit"] = Decimal(row["fit"])
    return tuple(kind(**row) for row in rows)


class FixtureGames(_Scoped):
    def __init__(self, scope, store, *, contracts, guard=None, validate=None):
        super().__init__(scope, store)
        self.contracts = contracts
        self.guard = guard
        self.validate = validate

    def _fixture(self, state, fixture_id):
        row = state.get("Fixture", {}).get(fixture_id)
        _require(row and row["id"] == fixture_id, "GRIDIRON_FIXTURE_UNKNOWN")
        spec = _spec(row, self.contracts.FixtureSpec, self.contracts.Phase)
        week = week_from_state(state, spec.week_id, self.scope)
        _check(
            (week.season_id, week.number, week.phase) == (spec.season_id, spec.week_number, spec.phase)
        )
        return spec, week, season_from_state(state, spec.season_id, self.scope)

    def _header(self, fixture, row):
        spec, _, season = fixture
        count = row["values"]["play_count"]
        result = self.contracts.GameResult(
            spec=spec, guard_reached=bool(self.guard and count and self.guard(count)), **row["values"]
        )
        _check(
            (row["id"], row["fixture_id"], row["revision"], row["rating_run_id"])
            == (result.id, spec.id, result.revision, result.rating_run_id)
        )
        _identity(result, season.league_id)
        return result

    def _read(self, state, fixture, revision=None):
        spec, week, season = fixture
        if revision is None:
            row = _latest(state, spec.id)
        else:
            row = state.get("GameResult", {}).get(_natural_id("GGR", spec.id, revision))
        if row is None:
            return None
        result = self._header(fixture, row)
        run = state["RatingRun"][result.rating_run_id]
        _check(run["week_id"] == week.id and run["outcome"] == "FROZEN", 52032)
        result = replace(
            result,
            slots=_group(state, "LineupSlot", result.id, self.contracts.LineupSlot),
            plays=_group(state, "Play", result.id, self.contracts.Play),
            box=_group(state, "BoxStat", result.id, self.contracts.BoxLine),
        )
        absent = result.outcome == "SIMULATED" and not result.plays
        _check(not absent or (season.closed and week.state == "CLOSED"))
        _verify(result, purged=absent)
        if self.validate and not absent:
            self.validate(result)
        return result

    def game_result(self, scope, fixture_id, revision=None):
        with self._transaction(scope) as state:
            _check(revision is None or type(revision) is int and revision > 0)
            return self._read(state, self._fixture(state, fixture_id), revision)

    def current_results(self, scope, season_id, through_week, *, include_box=False):
        with self._transaction(scope) as state:
            _check(type(through_week) is int and through_week >= 0 and type(include_box) is bool)
            season_from_state(state, season_id, scope)
            results = []
            for f in state.get("Fixture", {}).values():
                if f["season_id"] != season_id or f["week_number"] > through_week:
                    continue
                fixture = self._fixture(state, f["id"])
                row = _latest(state, f["id"])
                if row is None or row["rating_run_id"] != fixture[1].current_rating_run_id:
                    continue
                result = self._header(fixture, row)
                if include_box:
                    result = replace(
                        result, box=_group(state, "BoxStat", result.id, self.contracts.BoxLine)
                    )
                    _box(result)
                results.append(result)
            return tuple(sorted(results, key=lambda g: (g.spec.week_number, g.spec.slot)))

    @staticmethod
    def _subjects(state, result, week, season):
        """Check the original lineup against the active roster and frozen ratings at kickoff."""
        home, away = result.spec.home_franchise_id, result.spec.away_franchise_id
        run = result.rating_run_id
        clubs = (home, away)
        unknown = tuple(
            state["FranchiseRating"][run + ":" + club]["status"] == "UNKNOWN" for club in clubs
        )
        if result.outcome == "VOIDED":
            return
        if any(unknown):
            why = (
                "BOTH_RATINGS_UNKNOWN"
                if all(unknown)
                else "HOME_RATING_UNKNOWN"
                if unknown[0]
                else "AWAY_RATING_UNKNOWN"
            )
            _check(result.outcome == "RATING_UNKNOWN" and result.reason_code == why)
            return
        _check(result.outcome == "SIMULATED")
        counts = Counter((s.franchise_id, s.side) for s in result.slots)
        _check(
            all(
                counts[team, side] == n
                for team in clubs
                for side, n in (("OFFENSE", 11), ("DEFENSE", 11), ("SPECIAL", 2))
            ),
            52033,
        )
        _check(all(s.franchise_id in clubs for s in result.slots), 52034)
        roster = {
            (r["franchise_id"], r["player_id"])
            for r in state["RosterEntry"].values()
            if r["season_id"] == season.id
            and r["from_week"] <= week.number
            and (r["through_week"] is None or week.number <= r["through_week"])
        }
        _check(all((s.franchise_id, s.player_id) in roster for s in result.slots), 52035)
        _check(
            all(
                len({s.squad_kind for s in result.slots if s.franchise_id == team}) == 1
                for team in clubs
            ),
            52036,
        )
        _check(
            len(result.plays) == result.play_count
            and all(p.number == n for n, p in enumerate(result.plays, 1)),
            52037,
        )
        totals = (result.home_points, result.away_points)
        _check(
            tuple(sum(p.points for p in result.plays if p.scoring_franchise == team) for team in clubs)
            == totals,
            52038,
        )
        _check((result.plays[-1].home_after, result.plays[-1].away_after) == totals, 52039)
        winner = home if totals[0] > totals[1] else away if totals[1] > totals[0] else None
        _check(
            result.winner_franchise_id == winner
            if week.phase == "REGULAR"
            else result.winner_franchise_id in clubs,
            52040,
        )
        _check(result.box, 52041)
        _check(len({(s.franchise_id, s.side, s.position, s.slot) for s in result.slots}) == 48)
        _check(len({(b.player_id, b.stat_code) for b in result.box}) == len(result.box))
        for slot in result.slots:
            player = state["Player"][slot.player_id]
            _check(player["league_id"] == season.league_id)
            if slot.squad_kind == "AVATAR_SQUAD":
                _check(player["kind"] == "AVATAR")
                continue
            _check(slot.squad_kind == "PERSON_SQUAD" and player["kind"] == "SYNTHETIC_PERSON")
            key = run + ":" + slot.player_id
            rating = state["PlayerRating"][key]
            fit = state["PlayerPositionFit"][key]["positions"][slot.position]
            _check(
                rating["franchise_id"] == slot.franchise_id
                and rating["status"] == "READY"
                and slot.fit == Decimal(fit)
            )
            consent = max(
                (
                    (_instant(e["effective_at"]), _instant(e["decided_at"]), e["id"], e["decision"])
                    for e in state["Enrollment"].values()
                    if e["season_id"] == season.id
                    and e["player_id"] == slot.player_id
                    and _instant(e["effective_at"]) <= week.cutoff_utc
                ),
                default=None,
            )
            _check(consent and consent[-1] == "OPT_IN")

    def write_game_result(self, scope, result, slots=None, plays=None, box=None, *, now):
        with self._transaction(scope, write=True) as state:
            result = replace(
                result,
                **{
                    k: tuple(v)
                    for k, v in (("slots", slots), ("plays", plays), ("box", box))
                    if v is not None
                },
            )
            fixture = self._fixture(state, result.spec.id)
            spec, week, season = fixture
            _check(spec == result.spec and type(result.revision) is int and result.revision > 0)
            prior = self._read(state, fixture, result.revision)
            if prior:
                if prior.outcome == "SIMULATED" and not prior.plays and result.plays:
                    _verify(result)
                    result = replace(result, plays=())
                _same(prior == result)
                return False
            head = week.current_rating_run_id
            if season.closed or week.state != "RATING_FROZEN" or result.rating_run_id != head:
                raise GridironVersionConflict("GRIDIRON_VERSION_CONFLICT", 52020)
            _check(as_utc(now) >= week.cutoff_utc)
            _identity(result, season.league_id)
            last = _latest(state, spec.id)
            _check(
                result.revision == (last["revision"] + 1 if last else 1)
                and result.supersedes == (last["id"] if last else None)
                and (not last or last["rating_run_id"] != head or result.outcome == "VOIDED")
            )
            self._subjects(state, result, week, season)
            values = _plain({key: getattr(result, key) for key in _HEADER.values()})
            state.setdefault("GameResult", {})[result.id] = {
                "id": result.id,
                "fixture_id": spec.id,
                "revision": result.revision,
                "rating_run_id": head,
                "created_at_utc": as_utc(now).isoformat(),
                "values": values,
            }
            for table, name, _ in _CHILDREN:
                rows = getattr(result, name)
                _check(result.id not in state.get(table, {}))
                if rows:
                    state.setdefault(table, {})[result.id] = {
                        "game_result_id": result.id,
                        "count": len(rows),
                        "payload": pack(canonical_bytes(rows)),
                    }
            _check(self._read(state, fixture, result.revision) == result)
            return True
