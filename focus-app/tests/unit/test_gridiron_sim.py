"""A94/A105. Simulation, replay, roster isolation and football event accounting."""

import subprocess
import sys
from collections import Counter
from dataclasses import fields, replace
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, content_sha256, decode_canonical
from focus.gridiron import sim
from focus.gridiron.contracts import Franchise, FranchiseRating, Phase, RatingRunResult, RatingStatus
from focus.gridiron.game_contracts import FixtureSpec, GameResult
from focus.gridiron.identity import gridiron_id
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.roster import select_lineup
from focus.policy import load_policy

ROOT = Path(__file__).resolve().parents[2]
LEAGUE = gridiron_id("GLG", "SITE=DEMO;PROGRAM=787", "DEMO-LEAGUE")
SEASON = gridiron_id("GSN", LEAGUE, "2026")
WEEK = gridiron_id("GWK", SEASON, 1)
SEED = 3643610477029687211
DIGESTS = [
    "28342731b7d05c2a",
    "e673605e4ff307cc",
    "00ded0d337b34535",
    "59128109199895ac",
    "f11baaf6243217d7",
    "ce96f27bae136be2",
    "2a6882d474a1887b",
    "9e752e06f622c8f1",
    "9da5ddd34f6aabd4",
    "18469f2756f431ba",
    "eb402417cf002b82",
    "dd6ef6c3657b68ca",
    "012aa5397144398e",
    "97137ef243faa04a",
    "1602c216ab84f425",
    "40a6ce4f6269ccb3",
    "2a64973ee3149bbc",
    "01b684890a01703e",
    "0e87d73cbae0d78e",
    "e1a799b076b869bc",
]


def _policy():
    return GridironPolicy.from_policy(load_policy(ROOT, "gridiron-v1"))


@pytest.fixture(scope="module")
def sp():
    return _policy()


def _demo(policy):
    # League W1, slot 1. Frozen synthetic offense / defense tenths as in the
    # stage 24 demo. All 6 rows participate in centering, even the other pairs.
    teams = [
        Franchise(gridiron_id("GFR", LEAGUE, c), LEAGUE, c, "demo-" + c, c, c, "#001020", "#FFFFFF")
        for c in ("FLT", "RIV", "STL", "TRQ", "VLT", "WNG")
    ]
    spec = FixtureSpec(
        gridiron_id("GFX", SEASON, 1, 1), SEASON, WEEK, 1, 1, Phase.REGULAR, teams[0].id, teams[-1].id
    )
    ratings = tuple(
        FranchiseRating(
            t.id,
            RatingStatus.READY,
            Decimal("75.0"),
            Decimal("74.9" if t.code == "VLT" else "75.0"),
            Decimal("75.0"),
            (),
            (),
            "0" * 64,
            "demonstration",
        )
        for t in teams
    )
    run = RatingRunResult(
        gridiron_id("GRR", WEEK, 1, "0" * 64), WEEK, 1, "0" * 64, "READY", ratings, (), (), (), (), ()
    )
    lineups = tuple(
        select_lineup(t, (), (), policy, persons_enabled=False) for t in (teams[0], teams[-1])
    )
    return spec, run, lineups


def _example():
    sp = _policy()
    spec, run, lineups = _demo(sp)
    return sim.build_result(spec, LEAGUE, run, *lineups, sp)


@pytest.fixture(scope="module")
def demo():
    return _example()


def _playoff(spec):
    return replace(spec, phase=Phase.SEMIFINAL, home_seed=1, away_seed=4)


def test_splitmix_vectors_and_uniform():
    rng = sim.SplitMix64(0)
    assert [rng.next_u64() for _ in range(3)] == [
        0xE220A8397B1DCDAF,
        0x6E789E6AA1B965F4,
        0x06C45D188009454F,
    ]
    for _ in range(1_000_000):
        assert -15 <= rng.uniform_int(-15, 19) <= 19

    class Rigged(sim.SplitMix64):
        def next_u64(self):
            return next(draws)

    draws = iter([(1 << 64) - 1, 4])
    assert Rigged(0).uniform_int(1, 3) == 2
    assert not rng.chance(0) and rng.chance(1000000)
    with pytest.raises(ValueError):
        rng.uniform_int(1, 0)


def test_seed_derivation_and_width(sp):
    engine = sim.engine_version(sp)
    assert sim.game_seed(engine, LEAGUE, SEASON, 1, 1) == SEED
    # Pseudorandom synthetic ids generated deterministically for reproducibility.
    rng = sim.SplitMix64(0)
    for _ in range(100000):
        value = sim.game_seed(
            engine, LEAGUE, str(rng.next_u64()), rng.uniform_int(1, 32), rng.uniform_int(1, 100)
        )
        assert type(value) is int and 0 <= value < 1 << 63


def test_first_draws_recorded(demo):
    rng = sim.SplitMix64(SEED)
    assert rng.uniform_int(0, 1) == 1
    assert rng.uniform_int(0, 999999) == 616508
    assert [p.rng_digest for p in demo.plays[:20]] == DIGESTS
    assert demo.plays[0].possession == demo.spec.home_franchise_id
    assert demo.plays[0].outcome == "RETURNED"
    assert demo.plays[1].yard_line == 18


def test_same_inputs_same_log(sp, demo):
    raw = canonical_bytes(demo)
    assert canonical_bytes(_example()) == raw
    assert decode_canonical(raw, GameResult) == demo
    program = """from tests.unit.test_gridiron_sim import _example,canonical_bytes
import sys
sys.stdout.buffer.write(canonical_bytes(_example()))
"""
    assert subprocess.check_output([sys.executable, "-B", "-c", program], cwd=ROOT) == raw
    spec, run, lineups = _demo(sp)
    revised = sim.build_result(
        spec,
        LEAGUE,
        replace(run, id="revised", revision=2),
        *lineups,
        sp,
        revision=2,
        supersedes=demo.id,
    )
    assert revised.id != demo.id
    assert (revised.plays, revised.box, revised.seed) == (demo.plays, demo.box, demo.seed)
    assert revised.play_log_sha == demo.play_log_sha and revised.box_sha == demo.box_sha
    # P25-17. Independently serialize canonical rows, not per-play fingerprints.
    rows = [
        {f.name: getattr(play, f.name) for f in fields(play) if f.name != "play_sha"}
        for play in demo.plays
    ]
    assert demo.play_log_sha == content_sha256(rows)
    assert demo.play_log_sha != content_sha256([p.play_sha for p in demo.plays])
    assert [p.play_sha for p in demo.plays] == [content_sha256(row) for row in rows]
    assert demo.box_sha == content_sha256(
        sorted((b.player_id, b.stat_code, b.stat_value) for b in demo.box)
    )


def test_centering_ready_neutral_unknown_and_revised_third_party(sp, demo):
    spec, run, lineups = _demo(sp)
    assert sim.strengths(run)[spec.home_franchise_id].mu_off == Fraction(4499, 60)
    ratings = list(run.franchises)
    ratings[1] = replace(ratings[1], status=RatingStatus.NEUTRAL, offense=Decimal("62.3"))
    ratings[-2] = replace(ratings[-2], status=RatingStatus.UNKNOWN, offense=None, defense=None)
    updated = replace(run, franchises=tuple(ratings))
    strengths = sim.strengths(updated)
    assert len(strengths) == 5 and strengths[ratings[1].franchise_id].mu_off == Fraction(3623, 50)
    revision = sim.build_result(spec, LEAGUE, updated, *lineups, sp)
    assert revision.seed == demo.seed and revision.play_log_sha != demo.play_log_sha
    assert sim.adv10(70, 70, Fraction(1401, 20), 70) == -1
    assert sim.adv10(70, 70, 70, Fraction(1401, 20)) == 1
    assert sim.adv10(99, 1, 75, 75) == 200 and sim.adv10(1, 99, 75, 75) == -200


def test_touchdown_before_fumble(sp):
    spec, adv, squads = sim._pair(sp, (0, 0))
    game = sim._Game(spec, adv, squads, sp, SEED)

    class NoExtraDraw:
        calls = 0

        def uniform_int(self, lo, hi):
            self.calls += 1
            assert (lo, hi) == (0, 999999)
            return 500000

        def chance(self, ppm):
            pytest.fail("No fumble draw is permitted on a touchdown")

    game.rng = NoExtraDraw()
    game.y = 99
    assert game._run(0)[:2] == ("TOUCHDOWN", 100)
    assert game.rng.calls == 12


def test_outcomes_ignore_player_ratings(sp, demo):
    spec, run, lineups = _demo(sp)
    persons = tuple(
        replace(
            l,
            squad_kind="PERSON_SQUAD",
            slots=tuple(
                replace(
                    s,
                    player_id=gridiron_id("GPL", s.player_id, "fictional"),
                    fit=Decimal("93.2"),
                    squad_kind="PERSON_SQUAD",
                )
                for s in l.slots
            ),
        )
        for l in lineups
    )
    game = sim.build_result(spec, LEAGUE, run, *persons, sp)
    assert game.box_sha != demo.box_sha and game.lineup_sha != demo.lineup_sha
    assert (game.home_points, game.away_points) == (demo.home_points, demo.away_points)
    for a, b in zip(demo.plays, game.plays, strict=True):
        assert a.actor != b.actor
        assert replace(a, actor=b.actor, defender=b.defender, target=b.target, play_sha=b.play_sha) == b
        assert b.actor not in b.description
    assert (
        sim.build_result(
            spec, LEAGUE, run, replace(lineups[0], reason="LINEUP_FALLBACK_AVATARS"), lineups[1], sp
        ).lineup_sha
        == demo.lineup_sha
    )


@pytest.mark.parametrize(
    ("first", "last", "reason"),
    [
        (True, False, "HOME_RATING_UNKNOWN"),
        (False, True, "AWAY_RATING_UNKNOWN"),
        (True, True, "BOTH_RATINGS_UNKNOWN"),
    ],
)
def test_rating_unknown_not_simulated(sp, first, last, reason):
    spec, run, _ = _demo(sp)
    teams = tuple(
        replace(r, status=RatingStatus.UNKNOWN, offense=None, defense=None)
        if (i == 0 and first) or (i == 5 and last)
        else r
        for i, r in enumerate(run.franchises)
    )
    result = sim.build_result(spec, LEAGUE, replace(run, franchises=teams), None, None, sp)
    assert result.outcome == "RATING_UNKNOWN" and result.reason_code == reason
    assert not (result.slots or result.plays or result.box)
    assert all(
        v is None
        for v in (
            result.play_count,
            result.home_points,
            result.away_points,
            result.seed,
            result.play_log_sha,
            result.tiebreak_rule,
            result.winner_franchise_id,
        )
    )


def test_playoff_unknown_advances_higher_seed(sp):
    spec, run, _ = _demo(sp)
    result = sim.build_result(_playoff(spec), LEAGUE, replace(run, franchises=()), None, None, sp)
    assert result.tiebreak_rule == "HIGHER_SEED_BY_VOID"
    assert result.winner_franchise_id == spec.home_franchise_id


def test_invariant_failures_rejected(sp, demo):
    p = demo.plays[1]
    mutations = [
        replace(demo, home_points=demo.home_points + 1),
        replace(demo, slots=demo.slots[:-1]),
        replace(demo, slots=(replace(demo.slots[0], squad_kind="PERSON_SQUAD"), *demo.slots[1:])),
        replace(
            demo, slots=(replace(demo.slots[0], player_id=demo.slots[1].player_id), *demo.slots[1:])
        ),
        replace(demo, play_count=demo.play_count - 1),
        replace(demo, box=demo.box[1:]),
        replace(demo, box_sha="0" * 64),
        replace(demo, lineup_sha="0" * 64),
        replace(demo, play_log_sha="0" * 64),
    ]
    for forged in (
        replace(p, clock=910),
        replace(p, number=3),
        replace(p, points=6),
        replace(p, distance=0),
        replace(p, actor=demo.plays[0].actor),
        replace(p, play_sha="0" * 64),
        replace(p, rng_digest="f" * 16),
    ):
        mutations.append(replace(demo, plays=(demo.plays[0], forged, *demo.plays[2:])))
    for altered in mutations:
        with pytest.raises(ValueError, match="GRIDIRON_SIM_INVARIANT"):
            sim.validate_result(altered, sp)


def _real_time(sp, seed, *, playoff=False):
    spec, run, lineups = _demo(sp)
    power = sim.strengths(run)
    return sim.simulate_game(
        _playoff(spec) if playoff else spec,
        power[spec.home_franchise_id],
        power[spec.away_franchise_id],
        *lineups,
        sp,
        seed,
    )


def test_playoff_overtime_bounded(sp):
    for seed, rule in ((4, "OVERTIME"), (93, "HIGHER_SEED")):
        regular = _real_time(sp, seed)
        assert regular.home_points == regular.away_points
        assert regular.tiebreak_rule is None and regular.winner_franchise_id is None
        extra = _real_time(sp, seed, playoff=True)
        assert extra.plays[: len(regular.plays)] == regular.plays
        assert extra.went_to_overtime and extra.tiebreak_rule == rule
        assert (
            extra.winner_franchise_id == regular.plays[0].possession
            or extra.winner_franchise_id == regular.plays[0].defense
        )
        assert extra.plays[-1].quarter == 7
        home, away = _demo(sp)[0].home_franchise_id, _demo(sp)[0].away_franchise_id
        for quarter in range(5, 8):
            plays = [p for p in extra.plays if p.quarter == quarter]
            assert all(p.clock is None for p in plays)
            assert plays[0].possession == (home if quarter % 2 else away)
            assert plays[0].yard_line == 25 and plays[0].down == 1
            assert {p.possession for p in plays} == {home, away}
        if rule == "HIGHER_SEED":
            assert extra.home_points == extra.away_points and extra.winner_franchise_id == home
        else:
            assert extra.home_points > extra.away_points and extra.winner_franchise_id == home


def test_guard_retains_points(sp):
    constrained = replace(sp, sim_max_plays=5)
    log = _real_time(constrained, SEED, playoff=True)
    assert len(log.plays) == 5 and log.guard_reached
    assert log.home_points == log.away_points == 0
    assert log.tiebreak_rule == "HIGHER_SEED" and not log.went_to_overtime
    assert log.winner_franchise_id == _demo(sp)[0].home_franchise_id


def test_fourth_down_and_late_calls(sp):
    spec, adv, squads = sim._pair(sp, (0, 0))
    game = sim._Game(spec, adv, squads, sp, SEED)
    game.q, game.clock, game.down, game.y, game.t = 4, 301, 4, 39, 1
    assert game._fourth_call() == "PUNT"
    game.y = 40
    assert game._fourth_call() == "GO"
    game.y, game.t = 63, 4
    assert game._fourth_call() == "FIELD_GOAL"
    game.clock, game.points = 300, [0, 8]
    assert game._fourth_call() == "GO"
    game.points[1] += 1
    assert game._fourth_call() == "FIELD_GOAL" and game._pass_ppm() == 700000
    game.points = [7, 0]
    assert game._pass_ppm() == 250000
    game.q, game.clock, game.second = 5, None, True
    game.points = [0, 4]
    assert game._fourth_call() == "GO"
    game.points[1] = 3
    assert game._fourth_call() == "FIELD_GOAL"


@pytest.fixture(scope="module")
def sample(sp):
    """10k deterministic games. Keep only counters, never a season of play objects."""
    spec, run, lineups = _demo(sp)
    strength = sim.strengths(run)
    adv = sim._advantages(strength[spec.home_franchise_id], strength[spec.away_franchise_id], sp)
    squads = tuple(sim._squad(team, sp) for team in lineups)
    slots = lineups[0].slots + lineups[1].slots
    positions = {s.player_id: s.position for s in slots}
    counts = Counter()
    playoff = _playoff(spec)
    for seed in range(10000):
        active = spec if seed % 2 == 0 else playoff
        g = sim._Game(active, adv, squads, sp, seed, audit=False)
        plays = g.run()
        assert 0 < len(plays) < 400
        assert sim._validate_plays(active, plays, sp) == tuple(g.points)
        box = sim.box_from_plays(slots, plays)
        totals = Counter()
        for row in box:
            totals[row.stat_code] += row.stat_value
            if row.stat_code == "sacks":
                counts["sack_" + positions[row.player_id]] += row.stat_value
        regulation = [p for p in plays if p.quarter <= 4]
        assert regulation[-1].quarter == 4 and regulation[-1].clock == 0
        assert all(0 <= p.clock <= 900 for p in regulation)
        overtime = plays[len(regulation) :]
        assert all(p.clock is None and 5 <= p.quarter <= 7 for p in overtime)
        assert all(
            p.number == i
            and (p.distance is None or p.distance >= 1)
            and 0 <= p.yard_line <= 100
            and 0 <= p.end_yard_line <= 100
            for i, p in enumerate(plays, 1)
        )
        assert (plays[-1].home_after, plays[-1].away_after) == tuple(g.points)
        assert [sum(p.points for p in plays if p.scoring_franchise == f) for f in g.teams] == g.points
        assert totals["rush_yds"] == sum(p.yards for p in plays if p.play_type == "RUN")
        assert totals["rush_att"] == sum(p.play_type == "RUN" for p in plays)
        assert totals["pass_att"] + totals["sacked"] == sum(p.play_type == "PASS" for p in plays)
        assert (
            totals["sacks"]
            == totals["sacked"]
            == sum(p.play_type == "PASS" and p.target is None for p in plays)
        )
        assert (
            totals["pass_cmp"]
            == totals["rec"]
            == sum(p.play_type == "PASS" and p.yards > 0 for p in plays)
        )
        assert (
            totals["pass_yds"]
            == totals["rec_yds"]
            == sum(p.yards for p in plays if p.play_type == "PASS" and p.yards > 0)
        )
        assert totals["pass_td"] == totals["rec_td"]
        assert totals["pass_td"] + totals["rush_td"] == sum(p.outcome == "TOUCHDOWN" for p in plays)
        assert (
            totals["def_int"] == totals["int_thrown"] == sum(p.outcome == "INTERCEPTION" for p in plays)
        )
        assert (
            totals["fumbles_lost"]
            == totals["forced_fumbles"]
            == sum(p.outcome == "FUMBLE_LOST" for p in plays)
        )
        assert totals["punt_yds"] == sum(p.yards for p in plays if p.play_type == "PUNT")
        assert totals["kick_returns"] == sum(p.outcome == "RETURNED" for p in plays)
        assert totals["kick_return_yds"] == sum(p.yards for p in plays if p.outcome == "RETURNED")
        assert (
            totals["tackles"]
            == totals["rush_att"]
            + totals["sacks"]
            + totals["pass_cmp"]
            - totals["pass_td"]
            - totals["rush_td"]
        )
        assert sum(g.points) == 6 * (totals["pass_td"] + totals["rush_td"]) + 3 * totals[
            "fg_made"
        ] + totals["xp_made"] + 2 * (totals["two_pt_made"] + sum(p.outcome == "SAFETY" for p in plays))
        counts["overtime_games"] += bool(overtime)
        counts["games"] += 1
        counts.update(p.play_type for p in plays)
        counts.update(p.outcome for p in plays)
        counts.update(totals.keys())
    return counts


def test_no_play_spans_a_quarter_and_final_clock(sample):
    assert sample["games"] == 10000 and sample["overtime_games"] > 0


def test_play_log_invariants(sample):
    assert sample["games"] == 10000
    assert {
        k
        for k in sample
        if k.islower() and "_" in k or k in ("punts", "sacked", "rec", "sacks", "tackles")
    } >= {
        "pass_att",
        "pass_cmp",
        "pass_yds",
        "pass_td",
        "int_thrown",
        "sacked",
        "rush_att",
        "rush_yds",
        "rush_td",
        "fumbles_lost",
        "rec",
        "rec_yds",
        "rec_td",
        "tackles",
        "sacks",
        "def_int",
        "forced_fumbles",
        "fg_att",
        "fg_made",
        "xp_att",
        "xp_made",
        "two_pt_att",
        "two_pt_made",
        "punts",
        "punt_yds",
        "kick_returns",
        "kick_return_yds",
    }


def test_special_teams_present(sample):
    required = {
        "KICKOFF",
        "TOUCHBACK",
        "RETURNED",
        "PUNT",
        "FIELD_GOAL",
        "PAT",
        "TWO_POINT",
        "SAFETY",
        "PUNTED",
        "TOUCHDOWN",
        "TURNOVER_ON_DOWNS",
        "FUMBLE_LOST",
        "INTERCEPTION",
    }
    assert all(sample[key] > 0 for key in required)
    assert sample["sack_DL"] > 0 and sample["sack_LB"] > 0
    assert not sample["sack_QB"] and not sample["sack_DB"]


def test_calibration_cli_report_and_replay(tmp_path):
    from tests.unit.test_cli_contract import run

    out = tmp_path / "reports"
    command = "gridiron-calibrate --games 12 --seed 2601027"
    report = run(f"{command} --out {out}")["report"]
    assert sorted(p.name for p in out.iterdir()) == ["calibration.json", "calibration.md"]
    assert (out / "calibration.json").read_bytes() == canonical_bytes(report) + b"\n"
    text = (out / "calibration.md").read_text(encoding="utf-8")
    assert sim.calibration_markdown(report) == text
    assert "Synthetic" in text and "Incomplete" in text
    assert report["synthetic"] and not report["passed"]
    assert report["games_total"] == 60 and len(report["buckets"]) == 5
    assert report["elapsed_ns"] > 0 and Decimal(report["games_per_second"]) > 0
    assert report["games_per_second"] in text
    repeated = run(command)["report"]
    for key in ("elapsed_ns", "games_per_second"):
        report.pop(key)
        repeated.pop(key)
    assert report == repeated
    assert run("gridiron-calibrate --games 0 --seed 123", 2)["code"] == "INVALID_ARGUMENTS"
    assert run(command, 2, FOCUS_ROLE="web")["code"] == "ROLE_MISMATCH"
    assert run(command, 2, FOCUS_GRIDIRON_ENABLED="false")["code"] == "GRIDIRON_DISABLED"
    assert run(f"{command} --out {out / 'calibration.md'}", 3)["code"] == "CALIBRATION_IO_UNAVAILABLE"
