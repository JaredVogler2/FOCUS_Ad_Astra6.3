"""Stored, scope-bound season projections shared by the read-only Gridiron views.

The host injects the contract constructors and validated policy. This adapter
never opens a FOCUS artifact, follows a worker run or builds a new rating.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property
from hmac import compare_digest
from threading import Lock
from types import MappingProxyType
from weakref import WeakKeyDictionary

from focus.codec import canonical_bytes
from focus.data.fixture_store import FixtureStore
from focus.data.gridiron_fixture import FixtureWeeks
from focus.data.gridiron_weeks import WeekHead, _natural_id
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.timebase import as_utc


def _require(ok):
    if not ok:
        raise SqlError("GRIDIRON_READBACK_FAILED")


def _instant(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return as_utc(value) if value.tzinfo else value.replace(tzinfo=UTC)


def _immutable(value):
    if isinstance(value, dict):
        return MappingProxyType({k: _immutable(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(_immutable(v) for v in value)
    return value


# Compressed fixture groups are already scoped and independently checksummed.
# Retain one immutable journal generation per active fixture store, not a
# second mutable cache of expanded personal records or rendered responses.
_GENERATIONS = WeakKeyDictionary()
_LOCK = Lock()


def _fixture(store, scope):
    slot = "gridiron:" + scope
    with _LOCK:
        revision = store.revision_id(slot)
        item = _GENERATIONS.get(store)
        if not revision:
            _GENERATIONS.pop(store, None)
            return MappingProxyType({})
        if item and item[:2] == (slot, revision):
            return item[2]
        state = _immutable(store.get(slot))
        if revision != store.revision_id(slot):
            raise SqlError("GRIDIRON_VERSION_CONFLICT")
        _GENERATIONS[store] = slot, revision, state
        return state


@dataclass(frozen=True, slots=True)
class RatingHead:
    id: str
    week_id: str
    revision: int
    supersedes: str | None
    policy_id: str
    outcome: str
    algorithm_version: str
    cutoff_utc: datetime
    inputs_sha: str
    outputs_sha: str
    reason: str | None
    created_at: datetime


class GridironReadModels:
    """One selected season in the host's authenticated manufacturing scope."""

    available = False
    league = season = season_title = gate_context = None
    policy_status = "DEMONSTRATION"
    approval_ref = None
    player_cards_enabled = public_individual_leaderboards = False
    weeks = franchises = ()

    def __init__(self, services, *, contracts, policy, season_id=None):
        self.settings = services.settings
        self.scope = self.settings.scope_key
        self.store = services.repositories.plans.store
        self.contracts = contracts
        self.policy = policy
        self.state = None
        if self.settings.role != "web":
            raise SqlError("ROLE_MISMATCH")
        if not self.settings.gridiron_enabled or not policy.enabled:
            return
        _require(policy.policy_id == "GPO-" + services.policies.gridiron.content_sha)
        try:
            if isinstance(self.store, FixtureStore):
                _require(self.settings.mode == "fixture")
                self.state = _fixture(self.store, self.scope)
                self._setup_fixture(season_id, services.policies.gridiron)
            elif isinstance(self.store, SqlStore):
                self._setup_sql(season_id)
            else:
                raise SqlError("REPOSITORY_UNAVAILABLE")
            if self.season is None:
                return
            self._verify()
            self.gate_context = contracts.GateContext(self.league, policy, self.settings)
            self.available = True
        except (KeyError, TypeError, AttributeError, ValueError, IndexError):
            raise SqlError("GRIDIRON_READBACK_FAILED") from None

    def _setup_fixture(self, season_id, configured):
        state = self.state
        matches = (
            (row["start_iso_week"], sid, row)
            for sid, row in state.get("Season", {}).items()
            if (season_id is None or sid == season_id)
            and state.get("League", {}).get(row["league_id"], {}).get("scope") == self.scope
            and any(w["season_id"] == sid for w in state.get("Week", {}).values())
        )
        found = max(matches, default=None)
        if not found:
            return
        _, sid, s = found
        lid = s["league_id"]
        lg = state["League"][lid]
        _require(
            canonical_bytes(state["policies"][s["policy_id"]])
            == canonical_bytes(configured.content_document)
        )
        self.league = self.contracts.League(
            lid,
            self.scope,
            lg["code"],
            lg["title"],
            self.contracts.LeagueMode(lg["mode"]),
            lg["timezone"],
        )
        self.season = self.contracts.Season(
            sid,
            lid,
            s["code"],
            s["start_iso_week"],
            s["regular_weeks"],
            s["playoff_franchises"],
            s["franchise_count"],
            s["policy_id"],
            self.policy.week_evidence_lag_hours,
        )
        self.season_title = s["title"]
        self.player_cards_enabled = self.policy.player_cards_enabled
        self.public_individual_leaderboards = self.policy.individual_leaderboard_enabled
        reader = FixtureWeeks(self.scope, self.store, phase_type=self.contracts.Phase)
        self.weeks = tuple(reader._weeks(state, sid))
        entries = sorted(
            (f for f in state["SeasonFranchise"].values() if f["season_id"] == sid),
            key=lambda f: f["entry_ordinal"],
        )
        self.franchises = tuple(
            self.contracts.Franchise(
                **{
                    k: row[k]
                    for k in (
                        "id",
                        "league_id",
                        "code",
                        "focus_team",
                        "display_name",
                        "short_name",
                        "color_hex",
                        "ink_hex",
                    )
                }
            )
            for f in entries
            for row in (state["Franchise"][f["franchise_id"]],)
        )
        _require(
            all(
                team.id == entry["franchise_id"]
                for team, entry in zip(self.franchises, entries, strict=True)
            )
        )

    def _table(self, name):
        return self.store.resolve("gridiron." + name)

    def _setup_sql(self, season_id):
        table = self._table
        query = f"""
            SELECT TOP (1) w.LeagueId,w.LeagueCode,l.Title,w.LeagueMode,w.SiteTimezone,
                   w.SeasonId,w.SeasonCode,s.StartIsoWeek,w.RegularWeeks,w.PlayoffFranchises,
                   w.FranchiseCount,w.GridironPolicyId,s.Title,w.PolicyStatus,p.ApprovalRef,
                   w.PlayerCardsEnabled,w.PublicIndividualLeaderboards,p.ContentSha
            FROM {table("vLeagueWeek")} w
            JOIN {table("League")} l ON l.LeagueId=w.LeagueId
            JOIN {table("Season")} s ON s.SeasonId=w.SeasonId
            JOIN {table("Policy")} p ON p.GridironPolicyId=w.GridironPolicyId
            WHERE w.ScopeKey=%s AND CONVERT(varbinary(256),w.ScopeKey)=%s
        """
        binding = (self.scope, bytearray(self.scope.encode("utf-16-le")))
        args = binding
        if season_id is not None:
            query += " AND w.SeasonId=%s"
            args += (season_id,)
        with self.store.transaction() as cur:
            cur.execute(query + " ORDER BY s.StartIsoWeek DESC,w.SeasonId DESC", args)
            row = cur.fetchone()
            if not row or (season_id is not None and row[5] != season_id):
                return
            self.league = self.contracts.League(
                row[0], self.scope, row[1], row[2], self.contracts.LeagueMode(row[3]), row[4]
            )
            self.season = self.contracts.Season(
                row[5], row[0], *row[6:12], self.policy.week_evidence_lag_hours
            )
            self.season_title, self.policy_status, self.approval_ref = row[12:15]
            self.player_cards_enabled, self.public_individual_leaderboards = map(bool, row[15:17])
            _require(row[11] == "GPO-" + row[17])
            cur.execute(
                f"""SELECT w.WeekId,w.SeasonId,w.WeekNumber,w.Phase,w.WeekState,w.WeekVersion,
                  w.CurrentRatingRunId,COALESCE(r.Revision,0),w.WeekStartUtc,w.WeekEndUtc,
                  w.EvidenceCutoffUtc,w.IsoWeek
                FROM {table("vLeagueWeek")} w
                LEFT JOIN {table("RatingRun")} r ON r.WeekId=w.WeekId AND r.RatingRunId=w.CurrentRatingRunId
                  AND r.Outcome='FROZEN' AND r.GridironPolicyId=w.GridironPolicyId
                WHERE w.SeasonId=%s AND w.LeagueId=%s AND w.ScopeKey=%s AND CONVERT(varbinary(256),w.ScopeKey)=%s
                ORDER BY w.WeekNumber""",
                (self.season.id, self.league.id, *binding),
            )
            self.weeks = tuple(
                WeekHead(*r[:3], self.contracts.Phase(r[3]), *r[4:8], *map(_instant, r[8:11]), r[11])
                for r in cur.fetchall()
            )
            cur.execute(
                f"""SELECT f.FranchiseId,f.LeagueId,f.FranchiseCode,f.FocusTeam,
                f.DisplayName,f.ShortName,f.ColorHex,f.InkHex
                FROM {table("SeasonFranchise")} sf
                JOIN {table("Franchise")} f ON f.FranchiseId=sf.FranchiseId
                WHERE sf.SeasonId=%s AND f.LeagueId=%s ORDER BY sf.EntryOrdinal""",
                (self.season.id, self.league.id),
            )
            self.franchises = tuple(self.contracts.Franchise(*r) for r in cur.fetchall())

    def _verify(self):
        season, league = self.season, self.league
        _require(
            league.id == _natural_id("GLG", self.scope, league.code)
            and season.id == _natural_id("GSN", league.id, season.code)
            and season.policy_id == self.policy.policy_id
            and self.player_cards_enabled == self.policy.player_cards_enabled
            and self.public_individual_leaderboards == self.policy.individual_leaderboard_enabled
            and (
                self.policy_status == "DEMONSTRATION"
                or (
                    self.policy_status == "APPROVED" and self.approval_ref and self.approval_ref.strip()
                )
            )
            and len(self.weeks) == season.regular_weeks + season.playoff_franchises // 2
            and self.weeks[0].iso_week == season.start_iso_week
            and len(self.franchises) == len({f.id for f in self.franchises}) == season.franchise_count
        )
        for n, w in enumerate(self.weeks, 1):
            _require(
                w.number == n
                and w.season_id == season.id
                and w.id == _natural_id("GWK", season.id, n)
                and w.state in {"UPCOMING", "OPEN", "RATING_FROZEN", "SIMULATED", "CLOSED"}
                and (w.current_rating_run_id is None)
                == (w.revision == 0)
                == (w.state in {"UPCOMING", "OPEN"})
            )
        for f in self.franchises:
            _require(f.league_id == league.id and f.id == _natural_id("GFR", league.id, f.code))

    def week(self, number=None):
        if not self.weeks:
            return None
        if number is None:
            return next((w for w in reversed(self.weeks) if w.current_rating_run_id), self.weeks[0])
        return next((w for w in self.weeks if w.number == number), None)

    def franchise(self, franchise_id):
        return next((f for f in self.franchises if f.id == franchise_id), None)

    @cached_property
    def _published(self):
        by_id = {}
        if self.state is not None:
            selected = {week.id for week in self.weeks}
            for key, r in self.state.get("RatingRun", {}).items():
                if r["week_id"] not in selected or r["outcome"] != "FROZEN":
                    continue
                _require(r["id"] == key)
                by_id[key] = RatingHead(
                    key,
                    r["week_id"],
                    r["revision"],
                    r["supersedes"],
                    r["policy_id"],
                    r["outcome"],
                    r["algorithm_version"],
                    _instant(r["cutoff_utc"]),
                    r["inputs_sha"],
                    r["outputs_sha"],
                    r["reason"],
                    _instant(r["created_at_utc"]),
                )
        else:
            table = self._table
            with self.store.transaction() as cur:
                cur.execute(
                    f"""SELECT r.RatingRunId,r.WeekId,r.Revision,r.SupersedesRatingRunId,
                           r.GridironPolicyId,r.Outcome,r.AlgorithmVersion,r.EvidenceCutoffUtc,
                           r.InputsSha,r.OutputsSha,r.ReasonCode,r.CreatedAtUtc
                    FROM {table("RatingRun")} r
                    JOIN {table("vLeagueWeek")} w ON w.WeekId=r.WeekId
                    WHERE w.SeasonId=%s AND w.LeagueId=%s AND r.Outcome='FROZEN'""",
                    (self.season.id, self.league.id),
                )
                for r in cur.fetchall():
                    by_id[r[0]] = RatingHead(*r[:7], _instant(r[7]), *r[8:11], _instant(r[11]))
        # A worker can leave an unpublished revision. Follow only the stored
        # week pointer and its unbroken lineage, never max(revision) or a clock.
        published = {}
        for w in self.weeks:
            head = w.current_rating_run_id
            revisions = []
            while head:
                run = by_id.pop(head, None)
                _require(
                    run
                    and run.week_id == w.id
                    and run.revision == w.revision - len(revisions)
                    and run.revision > 0
                    and run.policy_id == self.season.policy_id
                    and run.cutoff_utc == w.cutoff_utc
                    and run.id == _natural_id("GRR", w.id, run.revision, run.inputs_sha)
                )
                revisions.append(run)
                head = run.supersedes
            _require(len(revisions) == w.revision)
            published[w.id] = tuple(reversed(revisions))
        return published

    def rating_runs(self, week):
        if isinstance(week, int):
            week = self.week(week)
        elif isinstance(week, str):
            week = next((w for w in self.weeks if w.id == week), None)
        if not week or week not in self.weeks:
            return ()
        return self._published[week.id]

    @property
    def _synthetic(self):
        return (
            self.available
            and self.league.mode == "FIXTURE"
            and self.settings.mode == "fixture"
            and self.policy.player_cards_fixture_synthetic_enabled
        )

    def _players(self, player_id=None):
        if not self.available:
            return ()
        tokens = player_id is not None
        _require(not tokens or self._synthetic)
        kinds = {"AVATAR", "SYNTHETIC_PERSON"} if self._synthetic else {"AVATAR"}
        if self.state is not None:
            rows = (
                (
                    key,
                    p["league_id"],
                    p["kind"],
                    p["alias"],
                    p["number"],
                    p["position"],
                    bytes.fromhex(p["token"]) if tokens and p["token"] else None,
                )
                for key, p in self.state.get("Player", {}).items()
                if p["league_id"] == self.league.id
                and p["kind"] in kinds
                and (player_id is None or player_id == key)
                and p["id"] == key
                and (not tokens or not p.get("retired_at_utc"))
            )
        else:
            # A game alias read cannot project a token. Even the gated player
            # path can request only synthetic identities, never live people.
            projected = "p.IdentityTokenHash" if tokens else "NULL"
            kind_filter = "p.PlayerKind='AVATAR'"
            if self._synthetic:
                kind_filter = "p.IsSynthetic=1 AND p.PlayerKind IN ('AVATAR','SYNTHETIC_PERSON')"
            args = (self.league.id,)
            if player_id is not None:
                kind_filter += (
                    " AND p.PlayerId=%s AND p.PlayerKind='SYNTHETIC_PERSON' AND p.RetiredAtUtc IS NULL"
                )
                args += (player_id,)
            with self.store.transaction() as cur:
                cur.execute(
                    f"""SELECT p.PlayerId,p.LeagueId,p.PlayerKind,p.Alias,p.JerseyNumber,
                          p.PreferredPosition,{projected} FROM {self._table("Player")} p
                    WHERE p.LeagueId=%s AND {kind_filter}""",
                    args,
                )
                rows = cur.fetchall()
        result = []
        for key, league_id, kind, alias, jersey, position, token in rows:
            _require(league_id == self.league.id and kind in kinds)
            if token is not None:
                _require(
                    tokens
                    and kind == "SYNTHETIC_PERSON"
                    and len(token) == 32
                    and key == _natural_id("GPL", league_id, kind, bytes(token).hex())
                )
            result.append(
                self.contracts.Player(
                    key,
                    league_id,
                    self.contracts.PlayerKind(kind),
                    alias,
                    jersey,
                    position,
                    bytes(token) if token is not None else None,
                )
            )
        return tuple(sorted(result, key=lambda p: p.id))

    @cached_property
    def aliases(self):
        # Historical lineups still need an alias after the player retires.
        return self._players()

    def synthetic_player(self, player_id=None, *, token=None):
        """Only the gated request's one synthetic identity, bound to this exact league."""
        if not self._synthetic or (player_id is None) == (token is None):
            return None
        if token is not None:
            player_id = _natural_id("GPL", self.league.id, "SYNTHETIC_PERSON", token.hex())
        rows = self._players(player_id)
        if not rows:
            return None
        (person,) = rows
        if person.kind != "SYNTHETIC_PERSON" or person.id != player_id or not person.token:
            return None
        if token is not None and not compare_digest(token, person.token):
            return None
        return person

    @cached_property
    def roster(self):
        if not self.available:
            return ()
        if self.state is not None:
            rows = (
                (
                    key,
                    r["season_id"],
                    r["franchise_id"],
                    r["player_id"],
                    r["position"],
                    r["from_week"],
                    r["through_week"],
                    r["membership_sha"],
                )
                for key, r in self.state.get("RosterEntry", {}).items()
                if r["season_id"] == self.season.id and r["id"] == key
            )
        else:
            with self.store.transaction() as cur:
                cur.execute(
                    f"""SELECT RosterEntryId,SeasonId,FranchiseId,PlayerId,PositionCode,
                         EffectiveFromWeek,EffectiveThroughWeek,MembershipReceiptSha
                    FROM {self._table("RosterEntry")} WHERE SeasonId=%s""",
                    (self.season.id,),
                )
                rows = cur.fetchall()
        players = {p.id for p in self.aliases}
        entries = []
        for row in rows:
            if row[3] not in players:
                continue
            entry = self.contracts.RosterEntry(*row)
            _require(
                entry.season_id == self.season.id
                and self.franchise(entry.franchise_id)
                and entry.id
                == _natural_id(
                    "GRS", entry.season_id, entry.franchise_id, entry.player_id, entry.from_week
                )
            )
            entries.append(entry)
        return tuple(sorted(entries, key=lambda e: (e.franchise_id, e.from_week, e.id)))

    @cached_property
    def enrollments(self):
        return self._enrollments()

    def enrollment_for(self, player_id):
        return self._enrollments(player_id) if player_id else ()

    def _enrollments(self, player_id=None):
        if not self._synthetic:
            return ()
        if self.state is not None:
            rows = (
                (key, e["season_id"], e["player_id"], e["decision"], e["decided_at"], e["effective_at"])
                for key, e in self.state.get("Enrollment", {}).items()
                if e["season_id"] == self.season.id
                and e["id"] == key
                and (player_id is None or e["player_id"] == player_id)
            )
        else:
            condition = "" if player_id is None else " AND e.PlayerId=%s"
            args = (self.season.id, self.league.id)
            if player_id is not None:
                args += (player_id,)
            with self.store.transaction() as cur:
                cur.execute(
                    f"""SELECT e.EnrollmentId,e.SeasonId,e.PlayerId,e.Decision,e.DecisionAtUtc,e.EffectiveAtUtc
                    FROM {self._table("Enrollment")} e JOIN {self._table("Player")} p ON p.PlayerId=e.PlayerId
                    WHERE e.SeasonId=%s AND p.LeagueId=%s AND p.IsSynthetic=1
                       AND p.PlayerKind='SYNTHETIC_PERSON'{condition}""",
                    args,
                )
                rows = cur.fetchall()
        people = {p.id for p in self.aliases if p.kind == "SYNTHETIC_PERSON"}
        entries = []
        for row in rows:
            if row[2] not in people or (player_id is not None and player_id != row[2]):
                continue
            e = self.contracts.Enrollment(*row[:4], _instant(row[4]), _instant(row[5]))
            _require(
                e.season_id == self.season.id
                and e.decision in {"OPT_IN", "OPT_OUT"}
                and e.decided_at <= e.effective_at
                and e.id == _natural_id("GEN", e.player_id, self.season.id, e.decided_at.isoformat())
            )
            entries.append(e)
        return tuple(sorted(entries, key=lambda e: (e.player_id, e.effective_at, e.decided_at, e.id)))
