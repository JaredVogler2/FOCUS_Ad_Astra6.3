"""Exercise the three scheduled cuts, historical receipts and post-retention replay."""

from collections import Counter
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.data.gridiron_inputs import FixtureInputs
from focus.data.gridiron_setup import save_setup
from focus.gridiron.league import build_setup
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.worker import replay, run_closed_weeks
from focus.orchestration import weekly_services
from focus.retention import run
from focus.runtime import build_services

CUTS = ("2026-10-22", "2026-10-23", "2026-11-15")


def exercise(root):
    settings = load_settings({"FOCUS_RUNTIME_DIR": str(root), "FOCUS_ROLE": "gridiron"})
    svc = build_services(settings)
    folder = settings.app_root / "fixtures/gridiron"
    setup = build_setup(
        strict_loads((folder / "demo_league.json").read_bytes()),
        settings,
        GridironPolicy.from_policy(svc.policies.gridiron),
        identity_key=b"TEST-GRIDIRON-IDENTITY",
        authorities=FixtureInputs.from_directory(settings.scope_key, folder / "demo_history"),
    )
    assert save_setup(svc, setup) == "created"
    slot = "gridiron:" + settings.scope_key
    store = svc.repositories.plans.store
    cuts = []
    for index, date in enumerate(CUTS):
        at = datetime.fromisoformat(date + "T12:00:00Z")
        current = replace(svc, clock=FixedClock(at))
        start = perf_counter_ns()
        weekly = weekly_services(current, at)
        key = "command|closed|" + date + "T12:00:00Z"
        receipt = run_closed_weeks(at, weekly, key, rebuild=index == 1)
        elapsed = perf_counter_ns() - start
        before = store.revision_id(slot)
        again = run_closed_weeks(at, weekly_services(current, at), key, rebuild=index == 1)
        assert store.revision_id(slot) == before
        assert canonical_bytes(receipt) == canonical_bytes(again)
        assert len(receipt["weeks"]) == (10, 1, 2)[index]
        assert all(r["to_state"] == "CLOSED" and not r["guard_hits"] for r in receipt["weeks"])
        if index == 0:
            heads = weekly.weeks.weeks(setup.season.id)
            old = [weekly.weeks.standings(setup.season.id, n) for n in range(1, 11)]
            original = weekly.current(10)
            assert not weekly.weeks.season_closed(setup.season.id)
        if index == 1:
            revised = weekly.weeks.weeks(setup.season.id)
            assert [h.number for h, p in zip(revised, heads, strict=True) if h != p] == [8]
            assert revised[7].revision == 2
            tables = [weekly.weeks.standings(setup.season.id, n) for n in range(1, 11)]
            changed = [n for n, (a, b) in enumerate(zip(old, tables, strict=True), 1) if a != b]
            assert changed == [8, 9, 10]
            current_games = weekly.current(10)
            pairs = [(g, h) for g, h in zip(original, current_games, strict=True) if g != h]
            assert len(pairs) == 3
            for g, h in pairs:
                assert g.spec == h.spec and g.spec.week_number == 8
                assert g.seed == h.seed and g.id == h.supersedes and h.revision == 2
                assert (
                    weekly.games.game_result(weekly.scope, g.spec.id, 1).play_log_sha == g.play_log_sha
                )
        cuts.append({"receipt": receipt, "wall_ns": elapsed, "repeat_unchanged": True})
    assert weekly.weeks.season_closed(setup.season.id)
    games = weekly.current(len(setup.weeks))
    events = Counter()
    for game in games:
        result = weekly.games.game_result(weekly.scope, game.spec.id)
        assert result.id == game.id
        if game.outcome == "RATING_UNKNOWN":
            assert not result.plays and result.seed is None
        else:
            for play in result.plays:
                events[play.play_type] += 1
                events[play.outcome] += 1
    special = ("KICKOFF", "TOUCHBACK", "RETURNED", "PUNT", "FIELD_GOAL", "PAT", "TWO_POINT", "SAFETY")
    assert all(events[k] for k in special)
    awards = weekly.weeks.awards(setup.season.id)
    assert any(
        a.award_code == "CHAMPION" and a.franchise_id == games[-1].winner_franchise_id for a in awards
    )
    checks = [(pairs[0][0].spec.id, 1), (pairs[0][1].spec.id, 2), (games[-1].spec.id, 1)]
    originals = [replay(weekly, *pair) for pair in checks]
    assert all(not r["regenerated"] for r in originals)
    later = datetime.fromisoformat("2030-01-01T12:00:00Z")
    retention = replace(svc, settings=replace(settings, role="retention"), clock=FixedClock(later))
    removed = {}
    for kind in ("GRIDIRON_REPLAY", "GRIDIRON_PLAYER_EVIDENCE"):
        receipt = run(retention, kind, True, key="test-season-" + kind)
        assert receipt.deleted > 0
        removed[kind] = receipt.deleted
    check = weekly_services(replace(svc, clock=FixedClock(later)), later)
    after = [replay(check, *pair) for pair in checks]
    assert after == [r | {"regenerated": True} for r in originals]
    assert check.current(len(setup.weeks)) == games
    return {
        "synthetic": True,
        "authority": "GAME_ONLY",
        "cuts": cuts,
        "revised_standings": changed,
        "new_game_revisions": len(pairs),
        "same_seed_count": sum(a.seed == b.seed for a, b in pairs),
        "same_log_count": sum(a.play_log_sha == b.play_log_sha for a, b in pairs),
        "season_closed": True,
        "outcomes": dict(Counter(g.outcome for g in games)),
        "special_events": {key: events[key] for key in special},
        "award_rows": dict(Counter(a.award_code for a in awards)),
        "game_headers_sha": content_sha256(games),
        "retention": removed,
        "replay_after_purge": after,
        "archive_bytes": sum(p.stat().st_size for p in root.rglob("*") if p.is_file()),
    }


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("Checks required")
    with TemporaryDirectory() as directory:
        print(canonical_bytes(exercise(Path(directory))).decode())
