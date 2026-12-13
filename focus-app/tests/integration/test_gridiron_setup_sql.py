"""Stage 24. Register a scoped fixture as the Gridiron principal and exercise its actual grants."""

import os
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.gridiron_inputs import FixtureInputs
from focus.data.gridiron_setup import (
    GridironAvatarReceipt,
    GridironIdempotencyConflict,
    GridironNotOptedIn,
    GridironRosterOverlap,
    GridironRosterScope,
    TeamMembershipUnverified,
    map_error,
    save_setup,
    verify_setup,
)
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.gridiron.league import build_setup
from focus.gridiron.policy import GridironPolicy
from focus.runtime import build_services
from tests.sql.test_pipeline_grants import principals  # noqa: F401

ROOT = Path(__file__).resolve().parents[2] / "fixtures/gridiron"


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_roster_rules_sql(principals, tmp_path):  # noqa: F811
    store = principals["gridiron"]
    settings = load_settings({"FOCUS_ROLE": "gridiron", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    services = build_services(settings, repositories=RuntimeRepositories(store))
    spec = strict_loads((ROOT / "demo_league.json").read_bytes())
    spec["league_code"] = "SQL-" + uuid4().hex
    setup = build_setup(
        spec,
        settings,
        GridironPolicy.from_policy(services.policies.gridiron),
        identity_key=b"TEST-GRIDIRON-IDENTITY",
        authorities=FixtureInputs.from_directory(settings.scope_key, ROOT / "demo_history"),
    )
    with pytest.raises(SqlError, match="GRIDIRON_SETUP_REQUIRED"):
        verify_setup(services, setup)
    assert save_setup(services, setup) == "created"
    assert save_setup(services, setup) == "unchanged"
    verify_setup(services, setup)
    with pytest.raises(SqlError, match="GRIDIRON_SETUP_CONFLICT"):
        save_setup(services, replace(setup, league=replace(setup.league, title="Changed")))
    avatar = next(r for r in setup.roster if not r.membership_sha)
    person = next(r for r in setup.roster if r.membership_sha and r.through_week is None)
    other = next(f.id for f in setup.franchises if f.id != person.franchise_id)
    never = next(
        p for p in setup.players if p.token and p.id not in {d.player_id for d in setup.enrollments}
    )
    procedure = store.resolve("gridiron.usp_AddRosterEntry")

    def attempt(entry):
        with store.transaction() as cur:
            cur.execute(
                f"DECLARE @r bit; EXEC {procedure} %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,@r OUTPUT; SELECT @r",
                (
                    entry.id,
                    entry.season_id,
                    entry.franchise_id,
                    entry.player_id,
                    entry.position,
                    entry.from_week,
                    entry.membership_sha,
                    "1" * 64,
                    entry.id,
                    setup.weeks[0].start_utc.replace(tzinfo=None).isoformat(),
                ),
            )
            return cur.fetchone()[0]

    assert attempt(person) == 1
    key = "GRS-" + "f" * 64
    for bad, code, kind in (
        (replace(person, franchise_id=other), 52010, GridironIdempotencyConflict),
        (replace(person, id=key, season_id="GSN-" + "0" * 64), 52011, GridironRosterScope),
        (replace(avatar, id=key, membership_sha="f" * 64), 52012, GridironAvatarReceipt),
        (replace(person, id=key, membership_sha=None), 52013, TeamMembershipUnverified),
        (replace(person, id=key, player_id=never.id), 52014, GridironNotOptedIn),
        (replace(person, id=key, franchise_id=other), 52015, GridironRosterOverlap),
    ):
        with pytest.raises(SqlError) as exc:
            attempt(bad)
        assert exc.value.number == code and isinstance(map_error(exc.value), kind)
    verify_setup(services, setup)
    with store.transaction() as cur:
        cur.execute(
            """
            SELECT COUNT(*) FROM gridiron.Audit a JOIN gridiron.RosterEntry r ON a.EntityId=r.RosterEntryId
            WHERE r.SeasonId=%s AND a.EventKind IN ('ROSTER_ADDED','ROSTER_ENDED')
        """,
            (setup.season.id,),
        )
        assert cur.fetchone() == (len(setup.roster) + 2,)
