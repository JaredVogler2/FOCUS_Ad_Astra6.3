"""A92. Validate setup before persistence, including consent and local week windows."""

import itertools
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.gridiron_inputs import FixtureInputs
from focus.data.gridiron_setup import save_setup, verify_setup
from focus.data.gridiron_store import Gridiron
from focus.data.sql import SqlError
from focus.gridiron.contracts import LeagueMode, Phase, PlayerKind
from focus.gridiron.identity import identity_token
from focus.gridiron.league import (
    build_setup,
    create_league,
    create_season,
    is_due,
    jersey_ink,
    week_windows,
)
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.roster import active_in
from focus.runtime import build_services

_ROOT = Path(__file__).resolve().parents[2] / "fixtures/gridiron"
_KEY = b"TEST-GRIDIRON-IDENTITY"


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    cfg = load_settings(
        {"FOCUS_ROLE": "gridiron", "FOCUS_RUNTIME_DIR": str(tmp_path_factory.mktemp("gridiron"))}
    )
    services = build_services(cfg)
    policy = GridironPolicy.from_policy(services.policies.gridiron)
    spec = strict_loads((_ROOT / "demo_league.json").read_bytes())
    authority = FixtureInputs.from_directory(cfg.scope_key, _ROOT / "demo_history")
    setup = build_setup(spec, cfg, policy, identity_key=_KEY, authorities=authority)
    return services, policy, spec, authority, setup


def test_week_windows_account_for_civil_time(data):
    _, policy, spec, _, setup = data
    assert setup.league.id.startswith("GLG-06ca527b") and setup.season.id.startswith("GSN-a5aa0d97")
    windows = setup.weeks
    assert len(windows) == 12 and all(w.phase == Phase.REGULAR for w in windows[:10])
    assert windows[-2].phase == Phase.SEMIFINAL and windows[-1].phase == Phase.FINAL
    assert windows[-1].iso_week == "2026-W44"
    assert windows[-1].start_utc == datetime(2026, 10, 26, 4, tzinfo=UTC)
    assert windows[-1].end_utc - windows[-1].start_utc == timedelta(hours=169)
    assert windows[-1].cutoff_utc == datetime(2026, 11, 4, 5, tzinfo=UTC)
    spring = week_windows(replace(setup.season, start_iso_week="2026-W10"), setup.league.timezone)
    assert spring[0].end_utc - spring[0].start_utc == timedelta(hours=167)
    assert spring[0].cutoff_utc == spring[0].end_utc + timedelta(hours=48)
    assert all(a.end_utc == b.start_utc for a, b in itertools.pairwise(windows))
    for count, playoffs in ((2, 2), (3, 2), (4, 4), (5, 4)):
        s = create_season(setup.league, spec | {"franchises": spec["franchises"][:count]}, policy)
        assert s.playoff_franchises == playoffs
        assert week_windows(s, "UTC")[-1].phase == Phase.FINAL
    regular = replace(setup.season, start_iso_week="2026-W53", playoff_franchises=0)
    assert week_windows(regular, "UTC")[1].iso_week == "2027-W01"
    assert len(week_windows(regular, "UTC")) == regular.regular_weeks
    with pytest.raises(ValueError, match="INVALID_GRIDIRON_WEEK"):
        week_windows(replace(regular, start_iso_week="2025-W53"), "UTC")


def test_week_due_uses_evaluation_watermark_and_previous_week(data):
    _, policy, _, _, setup = data
    first, week = setup.weeks[:2]
    cutoff = week.cutoff_utc
    before = cutoff - timedelta(microseconds=1)
    assert is_due(week, before, None, False, policy) == "CUTOFF_NOT_REACHED"
    assert is_due(week, cutoff, None, False, policy) == "EVALUATE_PENDING"
    assert is_due(week, cutoff, before, False, policy) == "EVALUATE_PENDING"
    assert is_due(week, cutoff, cutoff, False, policy) == "PREVIOUS_WEEK_OPEN"
    assert is_due(first, cutoff, cutoff, False, policy) is None
    assert is_due(week, cutoff, cutoff, True, policy, live=True) == "GRIDIRON_LIVE_NOT_CONFIRMED"
    assert (
        is_due(week, cutoff, cutoff, True, replace(policy, worker_max_attempts=9))
        == "GRIDIRON_POLICY_INVALID"
    )
    assert is_due(week, cutoff, cutoff, True, policy) is None


def test_jersey_ink_is_computed(data):
    services, policy, spec, authority, setup = data
    wrong = deepcopy(spec)
    expected = {f["code"]: f["ink_hex"] for f in spec["franchises"]}
    for f in wrong["franchises"]:
        f["ink_hex"] = "#111111"
    replay = build_setup(wrong, services.settings, policy, identity_key=_KEY, authorities=authority)
    assert setup == replay
    for f in setup.franchises:
        assert f.ink_hex == expected[f.code]
        c = [int(f.color_hex[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
        offset = 0.05 + sum(x * y for x, y in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))
        ratios = {"#000000": offset / 0.05, "#FFFFFF": 1.05 / offset}
        assert ratios[f.ink_hex] == max(ratios.values()) >= 4.5
    assert jersey_ink("#000000") == "#FFFFFF" and jersey_ink("#FFFFFF") == "#000000"


def test_mode_and_scope_cannot_be_overridden(data):
    services, policy, spec, _, _ = data
    cfg = services.settings
    live = replace(cfg, mode="live")
    for settings, mode, p, expected in (
        (cfg, "LIVE_TEAM", policy, "GRIDIRON_MODE_MISMATCH"),
        (live, "FIXTURE", policy, "GRIDIRON_MODE_MISMATCH"),
        (live, "LIVE_PERSONAL", policy, "PLAYER_CARDS_DISABLED"),
        (live, "LIVE_TEAM", policy, "GRIDIRON_LIVE_NOT_CONFIRMED"),
        (replace(cfg, gridiron_enabled=False), "FIXTURE", policy, "GRIDIRON_DISABLED"),
        (replace(cfg, scope_key=cfg.scope_key.lower()), "FIXTURE", policy, "SCOPE_MISMATCH"),
        (cfg, "FIXTURE", replace(policy, ratings_initial=-1), "GRIDIRON_POLICY_INVALID"),
    ):
        with pytest.raises(ValueError, match=expected):
            create_league(None, spec | {"mode": mode}, mode, settings, policy=p)

    class Spy:
        def team_authority(self, *args):
            pytest.fail("team authority queried in LIVE_TEAM")

    demo = build_setup(
        spec | {"mode": "LIVE_TEAM", "people": []},
        live,
        replace(policy, live_confirmed=True),
        authorities=Spy(),
    )
    assert demo.league.mode is LeagueMode.LIVE_TEAM
    assert len(demo.players) == 144 and all(p.kind == PlayerKind.AVATAR for p in demo.players)


def test_transfer_and_optout_never_expose_native_keys(data):
    services, policy, spec, authority, setup = data
    assert (len(setup.players), len(setup.enrollments), len(setup.roster)) == (300, 145, 289)
    assert len({p.alias for p in setup.players}) == len(setup.players)
    assert sum(p.kind is PlayerKind.AVATAR for p in setup.players) == 144
    tokens = {p.token: p.id for p in setup.players if p.token}
    entered = {
        p["code"]: tokens[identity_token(_KEY, setup.league.scope, p["person_id"])]
        for p in spec["people"]
    }
    for p in spec["people"]:
        if not p["decisions"]:
            assert not any(r.player_id == entered[p["code"]] for r in setup.roster)
    franchise_ids = {f.code: f.id for f in setup.franchises}
    for week in range(1, 13):
        active = [r for r in setup.roster if active_in(r, setup.season.id, week)]
        assert len(active) == len({r.player_id for r in active})
        by_player = {r.player_id: r.franchise_id for r in active}
        assert by_player[entered["FLT-24"]] == franchise_ids["FLT" if week < 5 else "WNG"]
        assert (entered["STL-24"] in by_player) == (week < 6)
    tampered = deepcopy(spec)
    person = next(p for p in tampered["people"] if p["transfer"])
    person["transfer"]["franchise"] = "RIV"
    with pytest.raises(ValueError, match="TEAM_MEMBERSHIP_UNVERIFIED"):
        build_setup(tampered, services.settings, policy, identity_key=_KEY, authorities=authority)


def test_setup_atomic_replay_and_exact_revalidation(data, tmp_path):
    services, _, _, _, setup = data
    services = build_services(replace(services.settings, runtime_dir=tmp_path))
    store = services.repositories.plans.store
    slot = "gridiron:" + setup.league.scope
    with pytest.raises(SqlError, match="GRIDIRON_SETUP_REQUIRED"):
        verify_setup(services, setup)
    assert not store.path.exists()
    assert save_setup(services, setup) == "created"
    before = store.get(slot)
    assert len(before["Audit"]) == len(setup.roster) + 2 + len(setup.franchises)
    assert b"PER-" not in canonical_bytes(before) and _KEY not in canonical_bytes(before)
    assert save_setup(services, setup) == "unchanged"
    verify_setup(services, setup)
    repo = Gridiron(store)
    assert repo.league(setup.league.scope, setup.league.id).id == setup.league.id
    assert repo.season(setup.league.scope, setup.season.id).id == setup.season.id
    changed = replace(setup, league=replace(setup.league, title="Conflicting title"))
    with pytest.raises(SqlError, match="GRIDIRON_SETUP_CONFLICT"):
        save_setup(services, changed)
    assert before == store.get(slot)
    with store.transaction(slot) as state:
        state["Week"][setup.weeks[0].id].update(state="OPEN", version=2)
    assert save_setup(services, setup) == "unchanged"
    assert store.get(slot)["Week"][setup.weeks[0].id]["state"] == "OPEN"
    with store.transaction(slot) as state:
        del state["Enrollment"][setup.enrollments[-1].id]
    for fn in (save_setup, verify_setup):
        with pytest.raises(SqlError, match="GRIDIRON_SETUP_CONFLICT"):
            fn(services, setup)
