"""Atomic synthetic league registration and read-only verification."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256

from focus.cli import gridiron_policy_projection
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.gridiron_store import League, Season, _id
from focus.data.sql import SqlError, bulk_insert
from focus.data.sql_store import SqlStore
from focus.ids import require_id
from focus.policy import policy_hashes


class GridironLockUnavailable(SqlError):
    pass


class GridironVersionConflict(SqlError):
    pass


class GridironIdempotencyConflict(SqlError):
    pass


class GridironRosterScope(SqlError):
    pass


class GridironAvatarReceipt(SqlError):
    pass


class TeamMembershipUnverified(SqlError):
    pass


class GridironNotOptedIn(SqlError):
    pass


class GridironRosterOverlap(SqlError):
    pass


class GridironDomainError(SqlError):
    pass


def map_error(error: SqlError) -> SqlError:
    number = error.number
    if number is None or not 52001 <= number <= 52099:
        return error
    if number in (52001, 52005, 52006, 52007, 52008, 52009):
        return GridironLockUnavailable(error.code, number)
    cls = {
        52003: GridironVersionConflict,
        52020: GridironVersionConflict,
        52010: GridironIdempotencyConflict,
        52011: GridironRosterScope,
        52012: GridironAvatarReceipt,
        52013: TeamMembershipUnverified,
        52014: GridironNotOptedIn,
        52015: GridironRosterOverlap,
    }.get(number, GridironDomainError)
    return cls(error.code, number)


_ACTOR = "focus-gridiron"
_ACTOR_HASH = sha256(_ACTOR.encode()).hexdigest()
_KEYS = {
    "Policy": "GridironPolicyId",
    "League": "LeagueId",
    "Season": "SeasonId",
    "Week": "WeekId",
    "Franchise": "FranchiseId",
    "SeasonFranchise": "FranchiseId",
    "Player": "PlayerId",
    "Enrollment": "EnrollmentId",
    "RosterEntry": "RosterEntryId",
}


def _check(ok, code="GRIDIRON_SETUP_MISMATCH"):
    if not ok:
        raise SqlError(code)


def _preflight(services, setup):
    cfg, policy = services.settings, services.policies.gridiron
    league, season = setup.league, setup.season
    _check(cfg.role == "gridiron", "ROLE_MISMATCH")
    _check(
        cfg.mode == "fixture" and league.mode == "FIXTURE" and policy.mode == "fixture",
        "DISPOSABLE_REPLICA_REQUIRED",
    )
    _check(league.scope == cfg.scope_key, "SCOPE_MISMATCH")
    _check(cfg.gridiron_enabled, "GRIDIRON_DISABLED")
    _check(
        policy.purpose == "GRIDIRON"
        and policy.scope == "DEMO"
        and policy_hashes(policy.content_document) == (policy.semantic_sha, policy.content_sha)
        and canonical_bytes(policy.content_document["values"]) == canonical_bytes(policy.values)
        and season.policy_id == "GPO-" + policy.content_sha
    )
    store = services.repositories.plans.store
    if isinstance(store, SqlStore):
        for settings in (cfg, store.factory.settings):
            if settings.sql_configured:
                _check(
                    settings.mode == "fixture"
                    and (settings.sql_host, settings.sql_port, settings.sql_database)
                    == ("127.0.0.1", 16393, "FOCUS_VERIFY"),
                    "DISPOSABLE_REPLICA_REQUIRED",
                )
        _check(store.factory.settings.sql_configured, "DISPOSABLE_REPLICA_REQUIRED")
    else:
        _check(isinstance(store, FixtureStore) and not cfg.sql_configured, "REPOSITORY_UNAVAILABLE")
    root = League(league.scope, league.code, league.title, str(league.mode), league.timezone, _ACTOR)
    season_row = Season(
        root.id,
        season.code,
        season.code,
        season.policy_id,
        season.start_iso_week,
        season.regular_weeks,
        season.playoff_franchises,
        season.franchise_count,
    )
    _check((league.id, season.id, season.league_id) == (root.id, season_row.id, root.id))
    return store, policy, root, season_row


def _records(policy, setup):
    """Define one bounded setup projection for SQL writes and exact scoped re-reads."""
    lg, s = setup.league, setup.season
    typed = gridiron_policy_projection(policy)
    _check(
        s.regular_weeks == typed.season_regular_weeks
        and s.lag_hours == typed.week_evidence_lag_hours
        and s.franchise_count == len(setup.franchises)
        and len(setup.weeks) == s.regular_weeks + s.playoff_franchises // 2
    )
    yield (
        "Policy",
        [
            {
                "GridironPolicyId": s.policy_id,
                "PolicyKey": policy.policy_key,
                "Revision": policy.revision,
                "ScopeKey": policy.scope,
                "Status": "DEMONSTRATION",
                "ApprovalRef": None,
                "PlayerCardsEnabled": typed.player_cards_enabled,
                "PublicIndividualLeaderboards": typed.individual_leaderboard_enabled,
                "EngineVersion": typed.sim_engine_version,
                "ContentSha": policy.content_sha,
                "Payload": canonical_bytes(policy.content_document),
                "EffectiveFromUtc": datetime.fromisoformat(
                    policy.content_document["effective_from_utc"]
                ),
            }
        ],
    )
    yield (
        "League",
        [
            {
                "LeagueId": lg.id,
                "ScopeKey": lg.scope,
                "LeagueCode": lg.code,
                "Title": lg.title,
                "Mode": str(lg.mode),
                "SiteTimezone": lg.timezone,
                "CreatedBy": _ACTOR,
                "RetiredAtUtc": None,
            }
        ],
    )
    yield (
        "Season",
        [
            {
                "SeasonId": s.id,
                "LeagueId": lg.id,
                "SeasonCode": s.code,
                "Title": s.code,
                "GridironPolicyId": s.policy_id,
                "StartIsoWeek": s.start_iso_week,
                "RegularWeeks": s.regular_weeks,
                "PlayoffFranchises": s.playoff_franchises,
                "FranchiseCount": s.franchise_count,
            }
        ],
    )
    weeks = []
    for n, week in enumerate(setup.weeks, 1):
        _check(week.season_id == s.id and week.id == _id("GWK", s.id, str(n)) and week.number == n)
        weeks.append(
            {
                "WeekId": week.id,
                "SeasonId": s.id,
                "WeekNumber": n,
                "Phase": str(week.phase),
                "IsoWeek": week.iso_week,
                "WeekStartUtc": week.start_utc,
                "WeekEndUtc": week.end_utc,
                "EvidenceCutoffUtc": week.cutoff_utc,
            }
        )
    yield "Week", weeks
    teams = {}
    for f in setup.franchises:
        _check(f.id == _id("GFR", lg.id, f.code) and f.league_id == lg.id and f.id not in teams)
        teams[f.id] = {
            "FranchiseId": f.id,
            "LeagueId": lg.id,
            "FranchiseCode": f.code,
            "FocusTeam": f.focus_team,
            "DisplayName": f.display_name,
            "ShortName": f.short_name,
            "ColorHex": f.color_hex,
            "InkHex": f.ink_hex,
            "Motto": None,
            "IsActive": True,
        }
    yield "Franchise", list(teams.values())
    yield (
        "SeasonFranchise",
        [
            {"SeasonId": s.id, "FranchiseId": f.id, "EntryOrdinal": n}
            for n, f in enumerate(sorted(setup.franchises, key=lambda f: f.code), 1)
        ],
    )
    players = {}
    for p in setup.players:
        require_id(p.id, "GPL")
        _check(p.league_id == lg.id and p.id not in players)
        if p.kind == "AVATAR":
            _check(p.token is None)
        else:
            _check(
                p.kind == "SYNTHETIC_PERSON"
                and isinstance(p.token, bytes)
                and len(p.token) == 32
                and p.id == _id("GPL", lg.id, str(p.kind), p.token.hex())
            )
        players[p.id] = {
            "PlayerId": p.id,
            "LeagueId": lg.id,
            "PlayerKind": str(p.kind),
            "IdentityTokenHash": p.token,
            "Alias": p.alias,
            "JerseyNumber": p.number,
            "PreferredPosition": p.position,
            "IsSynthetic": True,
            "RetiredAtUtc": None,
        }
    yield "Player", list(players.values())
    prior, decisions = {}, {}
    enrollment = []
    for e in sorted(setup.enrollments, key=lambda x: (x.player_id, x.effective_at, x.decided_at, x.id)):
        _check(
            e.season_id == s.id
            and e.player_id in players
            and players[e.player_id]["PlayerKind"] == "SYNTHETIC_PERSON"
            and e.id == _id("GEN", e.player_id, s.id, e.decided_at.isoformat())
            and e.decision in {"OPT_IN", "OPT_OUT"}
            and e.decided_at <= e.effective_at
        )
        decisions.setdefault(e.player_id, []).append(e)
        enrollment.append(
            {
                "EnrollmentId": e.id,
                "SeasonId": s.id,
                "PlayerId": e.player_id,
                "Decision": e.decision,
                "Source": "SELF",
                "NoticeVersion": "fixture-v1",
                "ProofSha": content_sha256(e),
                "DecisionAtUtc": e.decided_at,
                "EffectiveAtUtc": e.effective_at,
                "SupersedesEnrollmentId": prior.get(e.player_id),
            }
        )
        prior[e.player_id] = e.id
    yield "Enrollment", enrollment
    roster, through = [], {}
    for row in sorted(setup.roster, key=lambda r: (r.player_id, r.from_week)):
        first, last = row.from_week, row.through_week
        _check(
            row.franchise_id in teams
            and row.player_id in players
            and row.season_id == s.id
            and row.id == _id("GRS", s.id, row.franchise_id, row.player_id, str(first))
            and 1 <= first <= len(weeks)
            and (last is None or first <= last < len(weeks))
        )
        if through.get(row.player_id, 0) >= first:
            raise GridironRosterOverlap("GRIDIRON_ROSTER_OVERLAP", 52015)
        through[row.player_id] = last or len(weeks)
        reason = None
        if players[row.player_id]["PlayerKind"] == "AVATAR":
            if row.membership_sha is not None:
                raise GridironAvatarReceipt("GRIDIRON_ROSTER_AVATAR_RECEIPT", 52012)
            _check(last is None and row.position == players[row.player_id]["PreferredPosition"])
        else:
            if not row.membership_sha or not re.fullmatch("[a-f0-9]{64}", row.membership_sha):
                raise TeamMembershipUnverified("TEAM_MEMBERSHIP_UNVERIFIED", 52013)

            def opted_in(n, pid=row.player_id):
                at = setup.weeks[n - 1].start_utc
                return (
                    next(
                        (d.decision for d in reversed(decisions.get(pid, [])) if d.effective_at <= at),
                        None,
                    )
                    == "OPT_IN"
                )

            if not all(opted_in(n) for n in range(first, (last or len(weeks)) + 1)):
                raise GridironNotOptedIn("GRIDIRON_NOT_OPTED_IN", 52014)
            if last is not None:
                reason = "TRANSFERRED" if opted_in(last + 1) else "OPTED_OUT"
        roster.append(
            {
                "RosterEntryId": row.id,
                "SeasonId": s.id,
                "FranchiseId": row.franchise_id,
                "PlayerId": row.player_id,
                "PositionCode": row.position,
                "EffectiveFromWeek": first,
                "EffectiveThroughWeek": last,
                "EndReason": reason,
                "MembershipReceiptSha": row.membership_sha,
            }
        )
    yield "RosterEntry", roster


def _fixture_rows(setup, root, season, records):
    def plain(row):
        return strict_loads(canonical_bytes(row))

    weeks = {w.id: plain(w) for w in setup.weeks}
    players = {
        p.id: plain(replace(p, token=None)) | {"token": p.token.hex() if p.token else None}
        for p in setup.players
    }
    end = {r["RosterEntryId"]: r["EndReason"] for r in records["RosterEntry"]}
    return {
        "policies": {season.policy_id: strict_loads(records["Policy"][0]["Payload"])},
        "League": {root.id: plain(root)},
        "Season": {season.id: plain(season)},
        "Franchise": {f.id: plain(f) for f in setup.franchises},
        "SeasonFranchise": {
            season.id + ":" + row["FranchiseId"]: {
                "season_id": season.id,
                "franchise_id": row["FranchiseId"],
                "entry_ordinal": row["EntryOrdinal"],
            }
            for row in records["SeasonFranchise"]
        },
        "Week": weeks,
        "Player": players,
        "Enrollment": {e.id: plain(e) for e in setup.enrollments},
        "RosterEntry": {r.id: plain(r) | {"end_reason": end[r.id]} for r in setup.roster},
    }


def _audit(state, row, scope, event, entity, reason, timestamp):
    discriminator = "|1" if event == "FRANCHISE_UPSERTED" else ""
    raw = f"{event}|{row}{discriminator}".encode("utf-16-le")
    key = "GAU-" + sha256(raw).hexdigest()
    audits = state.setdefault("Audit", {})
    _check(key not in audits, "GRIDIRON_SETUP_CONFLICT")
    audits[key] = {
        "scope_key": scope,
        "event_kind": event,
        "actor_subject_hash": _ACTOR_HASH,
        "entity_kind": entity,
        "entity_id": row,
        "reason_code": reason,
        "request_id": row,
        "created_at_utc": timestamp.isoformat(),
    }


def _fixture(state, setup, root, season, expected, *, write):
    initial = season.id not in state.get("Season", {})
    if initial and not write:
        raise SqlError("GRIDIRON_SETUP_REQUIRED")
    changed = False
    for name, rows in expected.items():
        stored = state.get(name, {})
        if name in {"Enrollment", "SeasonFranchise", "RosterEntry", "Week"}:
            _check(
                not any(k not in rows and row["season_id"] == season.id for k, row in stored.items()),
                "GRIDIRON_SETUP_CONFLICT",
            )
        for key, row in rows.items():
            prior = stored.get(key)
            if prior is not None:
                _check(
                    all(k in prior and prior[k] == v for k, v in row.items()), "GRIDIRON_SETUP_CONFLICT"
                )
                continue
            _check(initial and write, "GRIDIRON_SETUP_CONFLICT")
            changed = True
            if name == "Week":
                row.update(state="UPCOMING", current_rating_run_id=None, version=1)
            elif name == "Franchise":
                row.update(version=1, is_active=True)
                _audit(
                    state,
                    key,
                    root.scope,
                    "FRANCHISE_UPSERTED",
                    name,
                    "UPSERT",
                    setup.weeks[0].start_utc,
                )
            elif name == "RosterEntry":
                _audit(
                    state,
                    key,
                    root.scope,
                    "ROSTER_ADDED",
                    name,
                    "ADD",
                    setup.weeks[row["from_week"] - 1].start_utc,
                )
                if row["end_reason"]:
                    _audit(
                        state,
                        key,
                        root.scope,
                        "ROSTER_ENDED",
                        name,
                        row["end_reason"],
                        setup.weeks[row["through_week"]].start_utc,
                    )
            state.setdefault(name, {})[key] = row
    return "created" if changed else "unchanged"


def _stamp(instant):
    return instant.astimezone(UTC).replace(tzinfo=None).isoformat(timespec="microseconds")


def _procedure(cur, store, name, row, setup):
    """The restricted principal never inserts or updates roster or franchise data directly."""
    identity = row[_KEYS[name]]
    if name == "Franchise":
        target = store.resolve("gridiron.usp_UpsertFranchise")
        cur.execute(
            f"DECLARE @v bigint; EXEC {target} %s,%s,%s,%s,%s,%s,%s,%s,NULL,1,0,%s,%s,%s,@v OUTPUT; SELECT @v",
            (
                identity,
                row["LeagueId"],
                row["FranchiseCode"],
                row["FocusTeam"],
                row["DisplayName"],
                row["ShortName"],
                row["ColorHex"],
                row["InkHex"],
                _ACTOR_HASH,
                identity,
                _stamp(setup.weeks[0].start_utc),
            ),
        )
        _check(cur.fetchone() == (1,), "GRIDIRON_SETUP_CONFLICT")
        return
    target = store.resolve("gridiron.usp_AddRosterEntry")
    start = row["EffectiveFromWeek"]
    cur.execute(
        f"DECLARE @r bit; EXEC {target} %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,@r OUTPUT; SELECT @r",
        (
            identity,
            row["SeasonId"],
            row["FranchiseId"],
            row["PlayerId"],
            row["PositionCode"],
            start,
            row["MembershipReceiptSha"],
            _ACTOR_HASH,
            identity,
            _stamp(setup.weeks[start - 1].start_utc),
        ),
    )
    _check(cur.fetchone() == (0,), "GRIDIRON_SETUP_CONFLICT")
    last = row["EffectiveThroughWeek"]
    if last is not None:
        target = store.resolve("gridiron.usp_EndRosterEntry")
        cur.execute(
            f"EXEC {target} %s,%s,%s,%s,%s,%s",
            (
                identity,
                last,
                row["EndReason"],
                _ACTOR_HASH,
                identity,
                _stamp(setup.weeks[last].start_utc),
            ),
        )


def _current(cur, store, name, columns, setup, *, write):
    table = "gridiron." + name
    columns = store.catalog.bulk_columns(table, columns)
    projection = ",".join(c.quoted for c in columns)
    by, identity = {
        "Policy": ("GridironPolicyId", setup.season.policy_id),
        "League": ("LeagueId", setup.league.id),
        "Franchise": ("LeagueId", setup.league.id),
        "Player": ("LeagueId", setup.league.id),
    }.get(name, ("SeasonId", setup.season.id))
    hints = (
        "WITH (UPDLOCK,HOLDLOCK)"
        if write and name in {"League", "Season", "Policy"}
        else "WITH (HOLDLOCK)"
    )
    target = store.resolve(table)
    cur.execute(f"SELECT {projection} FROM {target} {hints} WHERE [{by}]=%s", (identity,))
    result = {}
    for values in cur.fetchall():
        row = {
            c.name: (v.replace(tzinfo=UTC) if isinstance(v, datetime) else v)
            for c, v in zip(columns, values, strict=True)
        }
        result[row[_KEYS[name]]] = row
    return result


def _sql(cur, store, setup, records, *, write):
    if write:
        cur.execute(
            "DECLARE @rc int; EXEC @rc=sp_getapplock @Resource=%s, @LockMode='Exclusive',"
            "@LockOwner='Transaction', @LockTimeout=10000; SELECT @rc",
            ("GRIDIRON_SETUP:" + setup.league.id,),
        )
        if cur.fetchone()[0] < 0:
            raise GridironLockUnavailable("GRIDIRON_LOCK_UNAVAILABLE", 52001)
    season = store.resolve("gridiron.Season")
    cur.execute(f"SELECT LeagueId FROM {season} WITH (HOLDLOCK) WHERE SeasonId=%s", (setup.season.id,))
    existing = cur.fetchone()
    if not existing and not write:
        raise SqlError("GRIDIRON_SETUP_REQUIRED")
    if existing and existing[0] != setup.league.id:
        raise SqlError("SCOPE_MISMATCH")
    for name, rows in records.items():
        if not rows:
            if name == "Enrollment":
                target = store.resolve("gridiron.Enrollment")
                cur.execute(
                    f"SELECT TOP (1) 1 FROM {target} WITH (HOLDLOCK) WHERE SeasonId=%s",
                    (setup.season.id,),
                )
                _check(not cur.fetchone(), "GRIDIRON_SETUP_CONFLICT")
            continue
        expected = {row[_KEYS[name]]: row for row in rows}
        _check(len(expected) == len(rows), "GRIDIRON_SETUP_CONFLICT")
        columns = tuple(rows[0])
        stored = _current(cur, store, name, columns, setup, write=write)
        if name not in {"Franchise", "Player"}:
            _check(stored.keys() <= expected.keys(), "GRIDIRON_SETUP_CONFLICT")
        _check(
            all(stored[k] == expected[k] for k in stored.keys() & expected.keys()),
            "GRIDIRON_SETUP_CONFLICT",
        )
        missing = [r for k, r in expected.items() if k not in stored]
        if not missing:
            continue
        _check(not existing and write, "GRIDIRON_SETUP_CONFLICT")
        if name in {"RosterEntry", "Franchise"}:
            for row in missing:
                _procedure(cur, store, name, row, setup)
        else:
            if name == "Week":
                missing = [
                    row | {"State": "UPCOMING", "Version": 1, "UpdatedAtUtc": row["WeekStartUtc"]}
                    for row in missing
                ]
            if name == "SeasonFranchise":
                missing = [row | {"EnteredAtUtc": setup.weeks[0].start_utc} for row in missing]
            bulk_insert(cur, store.catalog, "gridiron." + name, missing, columns=tuple(missing[0]))
        stored = _current(cur, store, name, columns, setup, write=False)
        _check(all(stored.get(k) == v for k, v in expected.items()), "GRIDIRON_SETUP_CONFLICT")
    return "unchanged" if existing else "created"


def _apply(services, setup, *, write):
    store, policy, root, season = _preflight(services, setup)
    records = dict(_records(policy, setup))
    if isinstance(store, FixtureStore):
        slot = "gridiron:" + root.scope
        expected = _fixture_rows(setup, root, season, records)
        if not write:
            return _fixture(store.get(slot), setup, root, season, expected, write=False)
        with store.transaction(slot) as state:
            return _fixture(state, setup, root, season, expected, write=True)
    for attempt in range(2):
        try:
            with store.transaction() as cur:
                return _sql(cur, store, setup, records, write=write)
        except SqlError as exc:
            error = map_error(exc)
            if attempt == 0 and write and isinstance(error, GridironVersionConflict):
                continue
            if error is exc:
                raise
            raise error from None


def save_setup(services, setup) -> str:
    """Commit the complete setup or compare identical existing rows, preserving advanced week heads."""
    return _apply(services, setup, write=True)


def verify_setup(services, setup) -> None:
    """Require exact agreement with the previously saved immutable setup. Never repair it."""
    _apply(services, setup, write=False)
