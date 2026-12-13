from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from focus.data.gridiron_store import Gridiron, League, Season
from focus.data.sql import SqlError
from focus.policy import load_policy


def test_gridiron_demo_setup_replay_and_scope(store):
    repo = Gridiron(store)
    policy = load_policy(Path(__file__).resolve().parents[2], "gridiron-v1")
    league = League(
        policy.scope, "TEST-" + uuid4().hex, "Test β", "FIXTURE", "America/New_York", "contract"
    )
    season = Season(
        league.id, "2027-S1", "First season", "GPO-" + policy.content_sha, "2027-W02", 10, 2, 3
    )
    assert repo.league(league.scope, league.id) is None
    with pytest.raises(SqlError, match="GRIDIRON_SETUP_MISMATCH"):
        repo.setup_demo(policy, replace(league, mode="LIVE_TEAM"), season)
    assert repo.league(league.scope, league.id) is None
    for _ in range(2):
        repo.setup_demo(policy, league, season)
        assert repo.league(league.scope, league.id) == league
        assert repo.season(league.scope, season.id) == season
    for alias in ("wrong", league.scope.swapcase(), league.scope + " "):
        assert repo.season(alias, season.id) is None
        assert repo.league(alias, league.id) is None
    with pytest.raises(SqlError, match="GRIDIRON_SETUP_CONFLICT"):
        repo.setup_demo(policy, league, replace(season, regular_weeks=11))
    with pytest.raises(SqlError, match="GRIDIRON_SETUP_CONFLICT"):
        repo.setup_demo(policy, replace(league, title="New title"), season)
    assert repo.season(league.scope, season.id) == season
    assert repo.league(league.scope, league.id) == league
