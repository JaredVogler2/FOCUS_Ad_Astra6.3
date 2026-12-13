"""Durable weekly workflow over injected, scoped league capabilities.

No connection, plan mutation, scheduling or game execution belongs to a web read.
The host owns clocks, role checks, persistence and pipeline events.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from focus.codec import content_sha256
from focus.gridiron import league, sim
from focus.gridiron.cards import _league_gate, player_card_gate
from focus.gridiron.contracts import GateContext, Phase
from focus.gridiron.evidence import EvidenceReader, collect_week_evidence, franchise_meta
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.ratings import algorithm_version, latest_priors, rate_week
from focus.gridiron.roster import select_lineup

if TYPE_CHECKING:
    from focus.data.repositories import (
        GridironGameRepository,
        GridironRatingRepository,
        GridironWeekRepository,
    )


@dataclass(frozen=True, slots=True)
class WeeklyServices:
    setup: league.Setup
    policy: GridironPolicy
    reader: EvidenceReader
    weeks: GridironWeekRepository
    ratings: GridironRatingRepository
    games: GridironGameRepository
    actor: str
    owner: str
    now: Callable[[], datetime]
    identity_key: bytes | None = field(default=None, repr=False)
    checkpoint: Callable[[str], None] | None = None

    _teams: dict = field(default_factory=dict, repr=False, compare=False)

    @property
    def scope(self):
        return self.setup.league.scope

    @property
    def context(self):
        return GateContext(self.setup.league, self.policy, self.reader.settings)

    def current(self, number, *, box=False):
        return self.games.current_results(self.scope, self.setup.season.id, number, include_box=box)

    def head(self, week, *, team_only=False):
        if team_only and week.current_rating_run_id in self._teams:
            return self._teams[week.current_rating_run_id]
        read = self.ratings.franchise_result if team_only else self.ratings.rating_run
        run = read(self.scope, week.id, week.revision)
        if not run or run.id != week.current_rating_run_id or run.outcome != "FROZEN":
            raise ValueError("GRIDIRON_RATING_READBACK_FAILED")
        if team_only:
            self._teams[run.id] = run
        return run


def _evidence(svc, week, revision):
    return collect_week_evidence(
        svc.reader,
        svc.setup.league,
        svc.setup.season,
        week,
        svc.policy,
        identity_key=svc.identity_key,
        revision=revision,
    )


def _move(svc, head, state, at, request, rating=None, *, revise=False):
    args = (svc.actor, request, at)
    if revise:
        svc.weeks.revise_week_ratings(head.id, head.version, rating, "LATE_CORRECTION", *args)
    else:
        svc.weeks.advance_week(head.id, head.version, state, rating, *args)
    return svc.weeks.week(head.id)


def rate_and_freeze(svc, week, head, at, request, *, evidence=None):
    """Recover a committed run after interruption between the insert and head change."""
    revision = head.revision + 1
    prior = svc.ratings.rating_run(svc.scope, week.id, revision)
    if prior is None:
        ev = evidence or _evidence(svc, week, revision)
        if head.revision:
            original = svc.head(head, team_only=True)
            priors = {
                f.franchise_id: {a.code: a.prior for a in f.attributes if a.prior is not None}
                for f in original.franchises
            }
        else:
            earlier = svc.weeks.weeks(week.season_id, ("CLOSED",))
            priors = latest_priors(
                svc.head(h, team_only=True) for h in earlier if h.number < week.number
            )
        prior = rate_week(
            ev,
            priors,
            svc.policy,
            revision=revision,
            supersedes=head.current_rating_run_id,
            reason="LATE_CORRECTION" if head.revision else None,
        )
        svc.ratings.write_rating_run(
            svc.scope,
            prior,
            policy_id=svc.setup.season.policy_id,
            algorithm_version=algorithm_version(svc.policy),
            cutoff_utc=week.cutoff_utc,
            now=at,
            franchise_meta=franchise_meta(ev) if prior.outcome == "FROZEN" else {},
            expected_version=head.version,
        )
    if prior.outcome == "REJECTED":
        return head, prior.reason or "GRIDIRON_POLICY_INVALID"
    if prior.supersedes != head.current_rating_run_id:
        raise ValueError("GRIDIRON_REVISION_INVALID")
    return _move(svc, head, "RATING_FROZEN", at, request, prior.id, revise=bool(head.revision)), None


def revise_week(svc, week, head, at, request, evidence):
    if head.revision < 1:
        raise ValueError("GRIDIRON_REVISION_INVALID")
    if head.cutoff_utc < at - timedelta(days=svc.policy.revision_lookback_days):
        return head, "LATE_CORRECTION_IGNORED"
    return rate_and_freeze(svc, week, head, at, request, evidence=evidence)


def _fixtures(svc, week, at):
    if week.phase == Phase.REGULAR:
        expected = league.create_fixtures(svc.setup, week)
    else:
        n = week.number - 1
        rows = svc.weeks.standings(week.season_id, n)
        expected = league.playoff_fixtures(
            rows, week, semifinals=svc.current(n) if week.phase == Phase.FINAL else ()
        )
    stored = svc.weeks.fixtures(week.id)
    if not stored:
        svc.weeks.write_fixtures(week.id, expected, now=at)
        stored = svc.weeks.fixtures(week.id)
    if tuple(stored) != tuple(expected):
        raise ValueError("GRIDIRON_FIXTURE_CONFLICT")
    return stored


def play_week(svc, week, head, at, request):
    run = svc.head(head)
    teams = {f.id: f for f in svc.setup.franchises}
    known = sim.strengths(run)
    enabled = player_card_gate(svc.context) is None

    def lineup(fid):
        people = (p for p in run.players if p.franchise_id == fid)
        return select_lineup(teams[fid], people, run.fits, svc.policy, persons_enabled=enabled)

    for fixture in _fixtures(svc, week, at):
        old = svc.games.game_result(svc.scope, fixture.id)
        if old and old.rating_run_id == run.id:
            continue
        home, away = fixture.home_franchise_id, fixture.away_franchise_id
        starters = (lineup(home), lineup(away)) if home in known and away in known else (None, None)
        result = sim.build_result(
            fixture,
            svc.setup.league.id,
            run,
            *starters,
            svc.policy,
            revision=old.revision + 1 if old else 1,
            supersedes=old.id if old else None,
        )
        svc.games.write_game_result(svc.scope, result, now=at)
        if svc.checkpoint:
            svc.checkpoint("game_committed")
    return _move(svc, head, "SIMULATED", at, request)


def close_week(svc, week, head, at, request):
    season = svc.setup.season
    last = len(svc.setup.weeks)
    for n in (week.number, *svc.weeks.closed_week_numbers_after(season.id, week.number)):
        window = svc.setup.weeks[n - 1]
        games = svc.current(
            n,
            box=n == last
            and league.leaderboard_allowed(
                svc.setup, svc.policy, player_card_gate(svc.context) is None
            ),
        )
        table = league.build_standings(games, svc.setup, n)
        svc.weeks.rebuild_standings(season.id, n, table, now=at)
        previous = svc.weeks.awards(season.id)
        awards = league.awards_for_week(games, table, window, previous=previous)
        if n == last:
            awards += league.season_awards(
                games,
                svc.setup,
                svc.policy,
                previous=previous,
                cards_enabled=player_card_gate(svc.context) is None,
            )
        if awards:
            svc.weeks.append_awards(awards, now=at)
        if n < last and svc.setup.weeks[n].phase != Phase.REGULAR:
            _fixtures(svc, svc.setup.weeks[n], at)
    return _move(svc, head, "CLOSED", at, request)


def _summary(svc, week, initial, head, reason=None):
    result = {
        "week": week.iso_week,
        "week_id": week.id,
        "from_state": initial,
        "to_state": head.state,
        "revision": head.revision,
        "rating_revision": head.revision,
        "status": "not_due" if reason else "completed",
        "reasons": [reason] if reason else [],
        "franchises_by_status": {},
        "games_by_outcome": {},
    }
    if reason:
        return result
    run = svc.head(head, team_only=True)
    games = [g for g in svc.current(week.number) if g.spec.week_id == week.id]
    if len(games) != len(svc.weeks.fixtures(week.id)) or any(g.rating_run_id != run.id for g in games):
        raise ValueError("GRIDIRON_RESULTS_INCOMPLETE")
    result["games_by_outcome"] = dict(Counter(g.outcome for g in games))
    result["franchises_by_status"] = dict(Counter(str(f.status) for f in run.franchises))
    result["guard_hits"] = [g.spec.id for g in games if g.guard_reached]
    if result["guard_hits"]:
        result["reasons"].append("SIM_GUARD_REACHED")
    if head.revision > 1:
        result["reasons"].append("LATE_CORRECTION")
    result["game_digest"] = content_sha256(
        [(g.id, g.revision, g.play_log_sha, g.box_sha) for g in games]
    )
    result["standings_digest"] = content_sha256(svc.weeks.standings(week.season_id, week.number))
    return result


def _advance(svc, week, at, request, evidence, initial):
    head = svc.weeks.week(week.id)
    reason = None
    if head.state == "UPCOMING":
        if at < week.start_utc:
            return _summary(svc, week, initial, head, "CUTOFF_NOT_REACHED")
        head = _move(svc, head, "OPEN", at, request)
    if head.state == "OPEN":
        previous = (
            week.number == 1 or svc.weeks.week(svc.setup.weeks[week.number - 2].id).state == "CLOSED"
        )
        reason = league.is_due(
            week,
            at,
            svc.reader.inputs.evaluate_watermark(svc.scope),
            previous,
            svc.policy,
            live=svc.setup.league.mode != "FIXTURE",
        )
        if not reason:
            head, reason = rate_and_freeze(svc, week, head, at, request)
    elif evidence and svc.head(head, team_only=True).inputs_sha != evidence.inputs_sha:
        head, reason = revise_week(svc, week, head, at, request, evidence)
    if reason:
        return _summary(svc, week, initial, head, reason)
    if head.state == "RATING_FROZEN":
        head = play_week(svc, week, head, at, request)
    if head.state == "SIMULATED":
        head = close_week(svc, week, head, at, request)
    if head.state != "CLOSED":
        raise ValueError("GRIDIRON_WEEK_READBACK_FAILED")
    if week.number == len(svc.setup.weeks) and not svc.weeks.season_closed(week.season_id):
        svc.weeks.close_season(week.season_id, at)
    return _summary(svc, week, initial, head)


def process_week(svc, week, as_of, run_key, trigger_kind, *, evidence=None):
    lease = svc.weeks.claim_week_run(
        week.id,
        run_key,
        trigger_kind,
        svc.owner,
        svc.policy.worker_lease_seconds,
        now=svc.now(),
        max_attempts=svc.policy.worker_max_attempts,
    )
    if lease.status in ("completed", "not_due"):
        return lease.receipt
    initial = svc.weeks.week(week.id).state
    try:
        for attempt in range(2):
            try:
                result = _advance(svc, week, as_of, lease.id, evidence, initial)
                break
            except Exception as error:
                if attempt or getattr(error, "number", None) not in (52003, 52020, 52047):
                    raise
    except Exception as error:
        # A crash or SQL lock timeout leaves the run recoverable on lease expiry.
        if getattr(error, "number", None) not in (52001, 52005, 52006, 52007, 52008, 52009):
            code = (
                "GRIDIRON_SIM_INVARIANT"
                if 52031 <= (getattr(error, "number", 0) or 0) <= 52041
                else "GRIDIRON_WEEK_FAILED"
            )
            svc.weeks.finish_week_run(lease, "failed", {"code": code}, now=svc.now(), error_code=code)
        raise
    return svc.weeks.finish_week_run(lease, result["status"], result, now=svc.now()).receipt


def run_closed_weeks(as_of, services, run_key, trigger_kind="COMMAND", *, only=None, rebuild=False):
    """Check changes in order. Repair later projections before revising the next week."""
    svc = services
    if as_of.utcoffset() is None:
        raise ValueError("NAIVE_DATETIME")
    at = as_of.astimezone(UTC)
    result = {"status": "ok", "as_of": at, "weeks": [], "not_due": []}
    if svc.reader.settings.role != "gridiron" or svc.reader.settings.scope_key != svc.scope:
        raise ValueError("ROLE_MISMATCH")
    reason = _league_gate(svc.context) if svc.policy.enabled else "GRIDIRON_DISABLED"
    if reason:
        result["not_due"].append({"week": "*", "reason": reason})
        return result
    if svc.policy.week_close != "AFTER_LAST_CREDIT_DEADLINE_AND_EVALUATE":
        raise ValueError("GRIDIRON_POLICY_INVALID")
    windows = [w for w in svc.setup.weeks if only is None or w.iso_week == only]
    if not windows:
        raise ValueError("UNKNOWN_WEEK")
    season_closed = svc.weeks.season_closed(svc.setup.season.id)
    for week in windows:
        if svc.checkpoint:
            svc.checkpoint("week")
        stored = svc.weeks.week_run(week.id, run_key)
        if stored and stored.status in ("completed", "not_due"):
            item = stored.receipt
        else:
            head = svc.weeks.week(week.id)
            evidence = None
            if head.revision:
                ignore = season_closed or week.cutoff_utc < at - timedelta(
                    days=svc.policy.revision_lookback_days
                )
                # A directed rebuild also reports changes outside the mutable window.
                if (not ignore or rebuild or only) and at >= week.cutoff_utc:
                    candidate = _evidence(svc, week, head.revision + 1)
                    if svc.head(head, team_only=True).inputs_sha != candidate.inputs_sha:
                        if ignore:
                            result["not_due"].append(
                                {"week": week.iso_week, "reason": "LATE_CORRECTION_IGNORED"}
                            )
                            continue
                        evidence = candidate
                if head.state == "CLOSED" and not evidence and not stored:
                    if week.number == len(svc.setup.weeks) and not season_closed:
                        svc.weeks.close_season(week.season_id, at)
                    continue
            item = process_week(
                svc,
                week,
                at,
                run_key,
                "REVISION" if evidence else trigger_kind,
                evidence=evidence,
            )
        if item["status"] == "not_due":
            result["not_due"].append({"week": week.iso_week, "reason": item["reasons"][0]})
            break
        result["weeks"].append(item)
    return result


def replay(svc, fixture_id, revision=None):
    """Regenerate only from immutable team inputs and frozen lineup slots, even after purge."""
    saved = svc.games.game_result(svc.scope, fixture_id, revision)
    if not saved or saved.spec.season_id != svc.setup.season.id or saved.outcome != "SIMULATED":
        raise ValueError("GRIDIRON_REPLAY_UNAVAILABLE")
    head = svc.weeks.week(saved.spec.week_id)
    for number in range(head.revision, 0, -1):
        run = svc.ratings.franchise_result(svc.scope, head.id, number)
        if run and run.id == saved.rating_run_id:
            break
    else:
        raise ValueError("GRIDIRON_RATING_READBACK_FAILED")
    expected = sim.build_result(
        saved.spec,
        svc.setup.league.id,
        run,
        *sim.replay_lineups(saved),
        svc.policy,
        revision=saved.revision,
        supersedes=saved.supersedes,
    )
    if any(
        getattr(saved, k) != getattr(expected, k)
        for k in (
            "id",
            "engine_version",
            "seed",
            "play_log_sha",
            "box_sha",
            "lineup_sha",
            "play_count",
            "home_points",
            "away_points",
            "winner_franchise_id",
            "tiebreak_rule",
            "went_to_overtime",
        )
    ) or (saved.plays and saved.plays != expected.plays):
        raise ValueError("GRIDIRON_REPLAY_MISMATCH")
    return {
        "status": "ok",
        "fixture": fixture_id,
        "revision": saved.revision,
        "regenerated": not saved.plays,
        "plays": expected.play_count,
        "play_log_sha": expected.play_log_sha,
        "box_sha": expected.box_sha,
    }


def worker_rebuild_week(run, svc):
    from focus.codec import strict_loads

    if run.kind != "gridiron_rebuild_week" or run.role != "gridiron" or run.scope_key != svc.scope:
        raise ValueError("ROLE_MISMATCH")
    payload = strict_loads(run.request_payload)
    return run_closed_weeks(
        datetime.fromisoformat(payload["as_of"]),
        svc,
        run.idempotency_key,
        only=payload["week"],
        rebuild=payload["rebuild"],
    )
