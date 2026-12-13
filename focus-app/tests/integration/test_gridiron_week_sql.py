"""Full synthetic season and correction through the weekly worker and SQL repositories.

Use evidence/24/seed.sh with the corrected demo history. The two dated input
cuts use the verified fixture streams. Every result and receipt uses SQL.
"""

import os
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta
from importlib import import_module
from time import perf_counter

import pytest

from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.gridiron_inputs import FixtureInputs
from focus.data.gridiron_setup import save_setup
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore
from focus.gridiron import league
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.worker import replay, run_closed_weeks
from focus.orchestration import weekly_services
from focus.retention import run as retention_run
from focus.runtime import build_services
from tools.build_gridiron_demo import FIXTURE
from tools.gridiron_seed import _Bound, disposable_settings

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(
        os.getenv("FOCUS_CONTRACT_SQL") != "1" or os.getenv("FOCUS_GRIDIRON_SEED_STAGE") != "corrected",
        reason="Requires the isolated SQL Server 2022 test replica and corrected seed",
    ),
]
_KEY = b"TEST-GRIDIRON-IDENTITY"


def _at(day):
    return datetime.fromisoformat(f"2026-{day}T12:00:00Z")


def _cycle(services, spec, inputs, day, numbers, expected):
    at = _at(day)
    clocked = replace(services, clock=FixedClock(at))
    key = f"command|closed|2026-{day}T12:00:00Z"
    w = weekly_services(clocked, at, inputs=inputs, spec=spec)
    start = perf_counter()
    receipt = run_closed_weeks(at, w, key, rebuild=day == "10-23")
    duration = perf_counter() - start
    assert receipt["status"] == "ok"
    assert receipt["weeks"] == expected["weeks"]
    assert canonical_bytes(receipt) == canonical_bytes(expected)
    assert [row["week_id"] for row in receipt["weeks"]] == [w.setup.weeks[i - 1].id for i in numbers]
    assert all(row["to_state"] == "CLOSED" for row in receipt["weeks"])
    # A fresh owner and an empty in-process prior cache must recover the same committed receipts.
    again = weekly_services(clocked, at, inputs=inputs, spec=spec)
    start = perf_counter()
    repeated = run_closed_weeks(at, again, key, rebuild=day == "10-23")
    assert canonical_bytes(receipt) == canonical_bytes(repeated)
    print(
        "S25_SQL_CYCLE",
        day,
        len(numbers),
        round(duration, 3),
        round(perf_counter() - start, 3),
        flush=True,
    )
    for n in numbers:
        run = w.weeks.week_run(w.setup.weeks[n - 1].id, key)
        assert run.status == "completed" and run.attempts == 1
        assert run.trigger_kind == ("REVISION" if day == "10-23" else "COMMAND")
    return w


def _results(w, n):
    current = w.current(n)
    assert len({r.spec.id for r in current}) == len(current)
    sid = w.setup.season.id
    for week in range(1, n + 1):
        assert w.weeks.standings(sid, week) == tuple(league.build_standings(current, w.setup, week))
    return current


def _counts(cur, sid):
    cur.execute(
        """
        SELECT COUNT_BIG(*),SUM(CASE WHEN g.Outcome='SIMULATED' THEN 1 ELSE 0 END),
            SUM(COALESCE(g.PlayCount,0)),SUM(CASE WHEN g.Revision=2 THEN 1 ELSE 0 END)
        FROM gridiron.GameResult AS g JOIN gridiron.Fixture AS f ON f.FixtureId=g.FixtureId
        WHERE f.SeasonId=%s
    """,
        (sid,),
    )
    results, played, expected, corrections = cur.fetchone()
    assert (results, played, corrections) == (36, 34, 3)
    cur.execute(
        """
        SELECT COUNT_BIG(*) FROM gridiron.Play AS p
        JOIN gridiron.GameResult AS g ON g.GameResultId=p.GameResultId
        JOIN gridiron.Fixture AS f ON f.FixtureId=g.FixtureId WHERE f.SeasonId=%s
    """,
        (sid,),
    )
    plays = cur.fetchone()[0]
    cur.execute(
        """
        SELECT COUNT_BIG(*) FROM gridiron.PlayerRating AS p
        JOIN gridiron.RatingRun AS r ON r.RatingRunId=p.RatingRunId
        JOIN gridiron.Week AS w ON w.WeekId=r.WeekId WHERE w.SeasonId=%s
    """,
        (sid,),
    )
    people = cur.fetchone()[0]
    cur.execute(
        """
        SELECT COUNT_BIG(*) FROM gridiron.FranchiseRating AS f
        JOIN gridiron.RatingRun AS r ON r.RatingRunId=f.RatingRunId
        JOIN gridiron.Week AS w ON w.WeekId=r.WeekId WHERE w.SeasonId=%s
    """,
        (sid,),
    )
    assert cur.fetchone() == (13 * 6,)
    return plays, expected, people


class _UndoPreview(Exception):
    pass


def _retention(admin, worker, keeper, services, spec, inputs, w, history):
    sid = w.setup.season.id
    # All test leagues share the verified demo scope. Enclose the scope-wide retention
    # exercise in a rollback so the other cases keep their frozen evidence.
    with worker.transaction() as cur:
        before = _counts(cur, sid)
    assert before[0] == before[1] > 0 and before[2] > 0
    at = _at("11-15") + timedelta(
        days=max(w.policy.retention_replay_days, w.policy.retention_player_evidence_days) + 2
    )
    originals = tuple(replay(w, g.spec.id, g.revision) for g in history if g.outcome == "SIMULATED")
    assert len(originals) == 34 and not any(row["regenerated"] for row in originals)
    preserved = w.current(12, box=True)
    teams = {h.id: w.head(h, team_only=True) for h in w.weeks.weeks(sid)}
    with pytest.raises(_UndoPreview), admin.transaction() as cur:
        bound = _Bound(admin, cur)
        cur.execute(f"EXECUTE AS USER = '{keeper.user}'")
        keep = replace(
            services,
            settings=replace(services.settings, role="retention"),
            repositories=RuntimeRepositories(bound),
            clock=FixedClock(at),
        )
        for kind in ("GRIDIRON_PLAYER_EVIDENCE", "GRIDIRON_REPLAY"):
            preview = retention_run(keep, kind, False, key=sid)
            applied = retention_run(keep, kind, True, key=sid)
            assert preview.deleted == 0 and preview.eligible == applied.deleted > 0
            assert applied == retention_run(keep, kind, True, key=sid)
        cur.execute("REVERT")
        cur.execute(f"EXECUTE AS USER = '{worker.user}'")
        assert _counts(cur, sid) == (0, before[1], 0)
        read = weekly_services(
            replace(services, repositories=RuntimeRepositories(bound)), at, inputs=inputs, spec=spec
        )
        # A fresh reader must work after synthetic personal evidence is gone.
        assert read.current(12, box=True) == preserved
        for head in read.weeks.weeks(sid):
            assert read.head(head, team_only=True) == teams[head.id]
        regenerated = tuple(
            replay(read, g.spec.id, g.revision) for g in history if g.outcome == "SIMULATED"
        )
        assert regenerated == tuple({**row, "regenerated": True} for row in originals)
        assert _counts(cur, sid) == (0, before[1], 0)
        cur.execute("REVERT")
        print(
            "S25_SQL_REPLAY",
            len(regenerated),
            before[1],
            "plays, retained team ratings verified",
            flush=True,
        )
        raise _UndoPreview()
    with worker.transaction() as cur:
        assert _counts(cur, sid) == before


def test_weekly_sql_season_revision_and_replay():
    admin = SqlStore(SqlConnectionFactory(disposable_settings()))
    with import_module("evidence.24.store")._roles(admin) as (worker, keeper):
        cfg = replace(admin.factory.settings, role="gridiron", gridiron_enabled=True)
        services = build_services(cfg, repositories=RuntimeRepositories(worker))
        policy = GridironPolicy.from_policy(services.policies.gridiron)
        spec = strict_loads((FIXTURE / "demo_league.json").read_bytes())
        # Preserve the archived league code. It is part of every seed and foreign key.
        archive = strict_loads((cfg.app_root / "evidence/25/season.json").read_bytes())
        assert archive["synthetic"] and archive["authority"] == "GAME_ONLY"
        first_cut, revision_cut, last_cut = (item["receipt"] for item in archive["cuts"])
        inputs = FixtureInputs.from_directory(cfg.scope_key, FIXTURE / "demo_history")
        setup = league.build_setup(spec, cfg, policy, identity_key=_KEY, authorities=inputs)
        assert save_setup(services, setup) == "created"
        sid = setup.season.id
        first = _cycle(services, spec, inputs, "10-22", range(1, 11), first_cut)
        original = _results(first, 10)
        assert len(original) == 30 and Counter(
            g.spec.week_number for g in original if g.outcome == "RATING_UNKNOWN"
        ) == {6: 1, 7: 1}
        old = tuple(g for g in original if g.spec.week_number == 8)
        previous = first.weeks.weeks(sid)
        assert not first.weeks.season_closed(sid)
        corrected = FixtureInputs.from_directory(
            cfg.scope_key, FIXTURE / "demo_history", corrected=True
        )
        revised = _cycle(services, spec, corrected, "10-23", (8,), revision_cut)
        current = _results(revised, 10)
        assert tuple(g for g in current if g.spec.week_number != 8) == tuple(
            g for g in original if g.spec.week_number != 8
        )
        for a, b in zip(old, (g for g in current if g.spec.week_number == 8), strict=True):
            assert b.supersedes == a.id and b.seed == a.seed and b.rating_run_id != a.rating_run_id
            assert b.revision == 2 and b.spec == a.spec
        assert tuple(h.current_rating_run_id for h in previous[8:10]) == tuple(
            h.current_rating_run_id for h in revised.weeks.weeks(sid)[8:10]
        )
        final = _cycle(services, spec, corrected, "11-15", (11, 12), last_cut)
        results = _results(final, 12)
        assert len(results) == 33 and results[:30] == current
        assert content_sha256(results) == archive["game_headers_sha"]
        assert Counter(g.outcome for g in results) == archive["outcomes"]
        print("S25_SQL_FILE_PARITY", archive["game_headers_sha"], "three receipts verified", flush=True)
        assert final.weeks.season_closed(sid) and not final.weeks.close_season(sid, _at("11-15"))
        assert len(final.weeks.weeks(sid, ("CLOSED",))) == 12
        titles = {a.award_code: a.franchise_id for a in final.weeks.awards(sid) if not a.revoked}
        assert (
            titles["CHAMPION"] == results[-1].winner_franchise_id
            and titles["RUNNER_UP"] != titles["CHAMPION"]
        )
        with worker.transaction() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM gridiron.Audit WHERE EventKind='SEASON_CLOSED' AND EntityId=%s",
                (sid,),
            )
            assert cur.fetchone() == (1,)
        _retention(admin, worker, keeper, services, spec, corrected, final, (*old, *results))
